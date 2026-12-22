FROM golang:1.26-alpine AS build
WORKDIR /build
COPY go.mod go.sum ./
RUN go mod download
COPY cmd ./cmd
COPY internal ./internal
RUN CGO_ENABLED=0 go build -mod=readonly -trimpath -o /listening ./cmd/listening

FROM alpine:3.23
RUN apk add --no-cache ca-certificates
COPY --from=build /listening /usr/local/bin/listening
USER 65532:65532
ENV GIN_MODE=release
EXPOSE 8097
ENTRYPOINT ["/usr/local/bin/listening"]
