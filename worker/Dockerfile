# syntax=docker/dockerfile:1
# EN: ticket4u worker. Cross-compiled with Go (no emulation), shipped in a distroless image.
# FR: Worker ticket4u. Compilé en croisé avec Go (sans émulation), livré dans une image distroless.

FROM --platform=$BUILDPLATFORM golang:1.27.5-trixie AS build
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY *.go ./
RUN go vet ./... && go test ./...
ARG TARGETOS TARGETARCH
RUN CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go build -trimpath -ldflags="-s -w" -o /out/worker .

FROM gcr.io/distroless/static-debian13:nonroot
ARG APP_VERSION=dev
ENV APP_VERSION=${APP_VERSION}
COPY --from=build /out/worker /worker
# EN: distroless "nonroot" is UID 65532. FR: l'utilisateur « nonroot » de distroless a l'UID 65532.
USER 65532:65532
EXPOSE 9090
HEALTHCHECK --interval=10s --timeout=3s CMD ["/worker", "-healthcheck"]
ENTRYPOINT ["/worker"]
