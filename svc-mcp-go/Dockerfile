FROM golang:1.24-alpine AS build
WORKDIR /src
COPY go.mod .
COPY . .
RUN go build -o /mcp-server ./cmd/mcp-server

FROM alpine:3.21
COPY --from=build /mcp-server /mcp-server
EXPOSE 8002
CMD ["/mcp-server", "--transport=http", "--port=8002"]
