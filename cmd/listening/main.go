// Package main は配信用 API の起動、停止と接続プールを管理する。
package main

import (
	"context"
	"database/sql"
	"errors"
	"log"
	"net"
	"net/http"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/go-sql-driver/mysql"

	"github.com/KrumiChan/CatPjt-TranslaCat-listening/internal/catalog"
	"github.com/KrumiChan/CatPjt-TranslaCat-listening/internal/httpapi"
	"github.com/KrumiChan/CatPjt-TranslaCat-listening/internal/review"
)

// 必須の接続設定と公開目録に失敗した場合は待ち受けない。
func main() {
	if err := run(); err != nil {
		log.Fatal(err)
	}
}

// ローカルの隔離試験以外では検証付き TLS または同一ホストのソケットだけを許可する。
func secureDatabase(cfg *mysql.Config) bool {
	if cfg.Net == "unix" || cfg.TLSConfig == "true" {
		return true
	}
	host, _, err := net.SplitHostPort(cfg.Addr)
	return err == nil && net.ParseIP(host).IsLoopback()
}

// 収録前の目録は明示した開発モードでだけ許可する。
func run() error {
	token := os.Getenv("LISTENING_CORE_TOKEN")
	cfg, err := mysql.ParseDSN(os.Getenv("LISTENING_DSN"))
	if len(token) < 32 || err != nil || cfg.DBName == "" || cfg.MultiStatements || !secureDatabase(cfg) {
		return errors.New("invalid listening configuration")
	}
	file, err := os.Open(os.Getenv("LISTENING_CATALOG"))
	if err != nil {
		return errors.New("missing catalog")
	}
	defer file.Close()
	episodes, err := catalog.Load(file, os.Getenv("LISTENING_PREVIEW") != "1")
	if err != nil {
		return errors.New("invalid catalog or media")
	}

	// データベース接続を制限し、スキーマの準備を起動時に検査する。
	cfg.Timeout = 3 * time.Second
	cfg.ReadTimeout = 5 * time.Second
	cfg.WriteTimeout = 5 * time.Second
	if err := configureOCITLS(cfg); err != nil {
		return err
	}

	connector, err := mysql.NewConnector(cfg)
	if err != nil {
		return errors.New("invalid database configuration")
	}
	db := sql.OpenDB(connector)
	defer db.Close()
	db.SetMaxOpenConns(4)
	db.SetMaxIdleConns(1)
	db.SetConnMaxLifetime(5 * time.Minute)
	check, done := context.WithTimeout(context.Background(), 5*time.Second)
	defer done()
	if _, err := db.ExecContext(check, "SELECT owner_id FROM listening_mark LIMIT 0"); err != nil {
		return errors.New("listening database unavailable")
	}

	// 終了シグナルで受付を閉じてから処理中のリクエストを待つ。
	addr := os.Getenv("LISTENING_ADDR")
	if addr == "" {
		addr = ":8097"
	}
	server := &http.Server{
		Addr:              addr,
		Handler:           httpapi.Router(token, episodes, review.SQLStore{DB: db}),
		ReadHeaderTimeout: 3 * time.Second,
		ReadTimeout:       5 * time.Second,
		WriteTimeout:      8 * time.Second,
		IdleTimeout:       45 * time.Second,
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	result := make(chan error, 1)
	go func() { result <- server.ListenAndServe() }()
	select {
	case <-ctx.Done():
		drain, cancel := context.WithTimeout(context.Background(), 8*time.Second)
		defer cancel()
		return server.Shutdown(drain)
	case err := <-result:
		return err
	}
}
