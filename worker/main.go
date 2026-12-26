// ticket4u worker: takes orders from the "orders" list, issues tickets, writes them to PostgreSQL.
//
// EN: Each order moves from "orders" to "orders:processing" before it is handled (BLMOVE),
//
//	so a crash never loses it: it stays in "orders:processing" until it is done.
//	SIGTERM: the current order is finished, then the process exits.
//
// FR: Chaque commande passe de « orders » à « orders:processing » avant d'être traitée (BLMOVE) :
//
//	un plantage ne la perd jamais, elle reste dans « orders:processing » jusqu'à la fin.
//	SIGTERM : la commande en cours est terminée, puis le processus s'arrête.
package main

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"flag"
	"fmt"
	"log/slog"
	"net/http"
	"os"
	"os/signal"
	"strconv"
	"strings"
	"syscall"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/promauto"
	"github.com/prometheus/client_golang/prometheus/promhttp"
	"github.com/redis/go-redis/v9"
)

const (
	queue      = "orders"
	processing = "orders:processing"
	listenAddr = ":9090"
)

var (
	processed = promauto.NewCounterVec(prometheus.CounterOpts{
		Name: "orders_processed_total", Help: "Orders handled by the worker, by result.",
	}, []string{"result"})
	duration = promauto.NewHistogram(prometheus.HistogramOpts{
		Name: "order_processing_seconds", Help: "Time to handle one order.",
	})
	queueLen = promauto.NewGaugeVec(prometheus.GaugeOpts{
		Name: "orders_queue_length", Help: "Items in the order lists.",
	}, []string{"list"})
)

// Config comes only from environment variables. / La configuration vient seulement des variables d'environnement.
type Config struct {
	DBHost, DBPort, DBName, DBUser, DBPassword string
	CacheHost, CachePort, LogLevel, Version    string
	WorkDelay                                  time.Duration
}

func env(key, def string) string {
	if v, ok := os.LookupEnv(key); ok && v != "" {
		return v
	}
	return def
}

func loadConfig() (Config, error) {
	c := Config{
		DBHost: env("DB_HOST", "localhost"), DBPort: env("DB_PORT", "5432"),
		DBName: env("DB_NAME", "ticket4u"), DBUser: env("DB_USER", "ticket4u"),
		DBPassword: os.Getenv("DB_PASSWORD"),
		CacheHost:  env("CACHE_HOST", "localhost"), CachePort: env("CACHE_PORT", "6379"),
		LogLevel: env("LOG_LEVEL", "info"), Version: env("APP_VERSION", "dev"),
	}
	if path := os.Getenv("DB_PASSWORD_FILE"); path != "" {
		b, err := os.ReadFile(path)
		if err != nil {
			return c, fmt.Errorf("read DB_PASSWORD_FILE: %w", err)
		}
		c.DBPassword = strings.TrimSpace(string(b))
	}
	// EN: simulated work per order, to make queue scaling visible. FR: travail simulé par commande, pour rendre visible le scaling.
	ms, err := strconv.Atoi(env("WORK_DELAY_MS", "100"))
	if err != nil || ms < 0 {
		return c, fmt.Errorf("WORK_DELAY_MS must be a positive number of milliseconds")
	}
	c.WorkDelay = time.Duration(ms) * time.Millisecond
	return c, nil
}

func (c Config) DSN() string {
	return fmt.Sprintf("host=%s port=%s dbname=%s user=%s password=%s connect_timeout=3",
		c.DBHost, c.DBPort, c.DBName, c.DBUser, c.DBPassword)
}

func newLogger(level string) *slog.Logger {
	var l slog.Level
	if err := l.UnmarshalText([]byte(level)); err != nil {
		l = slog.LevelInfo
	}
	return slog.New(slog.NewJSONHandler(os.Stdout, &slog.HandlerOptions{Level: l}))
}

// ticketCode returns a short random code such as "T4U-1A2B3C4D". / Code court aléatoire.
func ticketCode() string {
	b := make([]byte, 4)
	_, _ = rand.Read(b)
	return "T4U-" + strings.ToUpper(hex.EncodeToString(b))
}

// redisLog sends go-redis internal messages to our JSON logger. / Envoie les messages internes de go-redis au logger JSON.
type redisLog struct{ log *slog.Logger }

func (r redisLog) Printf(_ context.Context, format string, v ...interface{}) {
	r.log.Warn(fmt.Sprintf(format, v...), "component", "go-redis")
}

type Worker struct {
	db    *pgxpool.Pool
	cache *redis.Client
	cfg   Config
	log   *slog.Logger
}

// handle issues the tickets of one order in a single transaction. It is safe to run twice.
// handle émet les billets d'une commande en une transaction. Peut être relancé sans risque.
func (w *Worker) handle(ctx context.Context, orderID string) (string, error) {
	tx, err := w.db.Begin(ctx)
	if err != nil {
		return "", err
	}
	defer func() { _ = tx.Rollback(ctx) }()

	var eventID, qty int
	var status string
	err = tx.QueryRow(ctx, `SELECT event_id, quantity, status FROM orders WHERE id = $1 FOR UPDATE`, orderID).
		Scan(&eventID, &qty, &status)
	if errors.Is(err, pgx.ErrNoRows) {
		return "unknown", nil
	}
	if err != nil {
		return "", err
	}
	if status != "pending" {
		return "duplicate", nil
	}
	time.Sleep(w.cfg.WorkDelay)

	tag, err := tx.Exec(ctx, `UPDATE events SET sold = sold + $1 WHERE id = $2 AND sold + $1 <= capacity`, qty, eventID)
	if err != nil {
		return "", err
	}
	result := "completed"
	if tag.RowsAffected() == 0 {
		result = "failed"
		_, err = tx.Exec(ctx, `UPDATE orders SET status = 'failed', reason = 'sold out', updated_at = now() WHERE id = $1`, orderID)
	} else {
		for i := 0; i < qty && err == nil; i++ {
			_, err = tx.Exec(ctx, `INSERT INTO tickets (code, order_id) VALUES ($1, $2)`, ticketCode(), orderID)
		}
		if err == nil {
			_, err = tx.Exec(ctx, `UPDATE orders SET status = 'completed', updated_at = now() WHERE id = $1`, orderID)
		}
	}
	if err != nil {
		return "", err
	}
	return result, tx.Commit(ctx)
}

// run takes orders until ctx is cancelled. / Traite les commandes jusqu'à l'annulation de ctx.
func (w *Worker) run(ctx context.Context) {
	if n, err := w.cache.LLen(ctx, processing).Result(); err == nil && n > 0 {
		w.log.Warn("orders left in processing list by a previous worker", "list", processing, "count", n)
	}
	for ctx.Err() == nil {
		// EN: short timeout so SIGTERM is noticed quickly. FR: délai court pour voir SIGTERM rapidement.
		id, err := w.cache.BLMove(ctx, queue, processing, "RIGHT", "LEFT", 2*time.Second).Result()
		if errors.Is(err, redis.Nil) || ctx.Err() != nil {
			continue
		}
		if err != nil {
			w.log.Error("cannot read the queue", "error", err)
			time.Sleep(time.Second)
			continue
		}
		// EN: a new context: an order in progress is finished even after SIGTERM.
		// FR: un nouveau contexte : une commande commencée est terminée même après SIGTERM.
		jobCtx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
		start := time.Now()
		result, err := w.handle(jobCtx, id)
		duration.Observe(time.Since(start).Seconds())
		if err != nil {
			processed.WithLabelValues("error").Inc()
			w.log.Error("order failed, it stays in the processing list", "order_id", id, "error", err)
		} else {
			processed.WithLabelValues(result).Inc()
			w.cache.LRem(jobCtx, processing, 1, id)
			w.log.Info("order handled", "order_id", id, "result", result,
				"duration_ms", time.Since(start).Milliseconds())
		}
		cancel()
	}
}

func (w *Worker) ready(ctx context.Context) error {
	ctx, cancel := context.WithTimeout(ctx, 2*time.Second)
	defer cancel()
	if err := w.db.Ping(ctx); err != nil {
		return fmt.Errorf("db: %w", err)
	}
	if err := w.cache.Ping(ctx).Err(); err != nil {
		return fmt.Errorf("cache: %w", err)
	}
	return nil
}

func (w *Worker) routes() *http.ServeMux {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /healthz", func(rw http.ResponseWriter, _ *http.Request) {
		_, _ = rw.Write([]byte(`{"status":"ok"}`))
	})
	mux.HandleFunc("GET /readyz", func(rw http.ResponseWriter, r *http.Request) {
		if err := w.ready(r.Context()); err != nil {
			rw.WriteHeader(http.StatusServiceUnavailable)
			_, _ = fmt.Fprintf(rw, `{"status":"not ready","error":%q}`, err.Error())
			return
		}
		_, _ = rw.Write([]byte(`{"status":"ready"}`))
	})
	mux.HandleFunc("GET /version", func(rw http.ResponseWriter, _ *http.Request) {
		_, _ = fmt.Fprintf(rw, `{"version":%q}`, w.cfg.Version)
	})
	mux.Handle("GET /metrics", promhttp.Handler())
	return mux
}

// healthcheck lets "docker run ... worker -healthcheck" work in a distroless image (no curl, no shell).
// healthcheck permet le health check Docker dans une image distroless (sans curl ni shell).
func healthcheck() int {
	c := http.Client{Timeout: 2 * time.Second}
	resp, err := c.Get("http://127.0.0.1" + listenAddr + "/healthz")
	if err != nil || resp.StatusCode != http.StatusOK {
		return 1
	}
	return 0
}

func main() {
	check := flag.Bool("healthcheck", false, "probe /healthz and exit 0 or 1")
	flag.Parse()
	if *check {
		os.Exit(healthcheck())
	}

	cfg, err := loadConfig()
	log := newLogger(cfg.LogLevel)
	if err != nil {
		log.Error("bad configuration", "error", err)
		os.Exit(1)
	}
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGTERM, syscall.SIGINT)
	defer stop()

	db, err := pgxpool.New(ctx, cfg.DSN())
	if err != nil {
		log.Error("bad database settings", "error", err)
		os.Exit(1)
	}
	defer db.Close()
	redis.SetLogger(redisLog{log})
	cache := redis.NewClient(&redis.Options{Addr: cfg.CacheHost + ":" + cfg.CachePort})
	defer func() { _ = cache.Close() }()

	w := &Worker{db: db, cache: cache, cfg: cfg, log: log}
	srv := &http.Server{Addr: listenAddr, Handler: w.routes(), ReadHeaderTimeout: 5 * time.Second}
	go func() {
		if err := srv.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
			log.Error("http server failed", "error", err)
			stop()
		}
	}()
	go func() {
		for t := time.NewTicker(5 * time.Second); ctx.Err() == nil; <-t.C {
			for _, l := range []string{queue, processing} {
				if n, err := cache.LLen(ctx, l).Result(); err == nil {
					queueLen.WithLabelValues(l).Set(float64(n))
				}
			}
		}
	}()

	log.Info("worker started", "version", cfg.Version, "work_delay_ms", cfg.WorkDelay.Milliseconds())
	w.run(ctx)
	log.Info("worker stopping: current order finished")
	shutdownCtx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	_ = srv.Shutdown(shutdownCtx)
}
