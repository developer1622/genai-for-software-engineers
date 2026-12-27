FROM golang:1.24-alpine AS build
WORKDIR /src
COPY go.mod .
COPY . .
RUN go build -o /orchestrator ./cmd/orchestrator

FROM alpine:3.21
COPY --from=build /orchestrator /orchestrator
EXPOSE 8000
CMD ["/orchestrator"]
