// Package main は外部へ公開せず、新しい配信用ディレクトリに音源と目録を作成する。
package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"net/http"
	"net/url"
	"os"
	"os/signal"
	"path/filepath"
	"strings"
	"time"

	"github.com/KrumiChan/CatPjt-TranslaCat-listening/internal/catalog"
	"github.com/KrumiChan/CatPjt-TranslaCat-listening/internal/recording"
)

// 入力ディレクトリがあれば録音のみを使い、欠損を有料合成で補わない。
func selectSource(episodes []catalog.Episode) (recording.Source, error) {
	if root := os.Getenv("LISTENING_WAV_DIR"); root != "" {
		return func(ctx context.Context, id string, index int, line catalog.Line) ([]byte, error) {
			return os.ReadFile(filepath.Join(root, id, fmt.Sprintf("%03d.wav", index)))
		}, nil
	}

	// 未登録の話者が後半にいても、最初の有料リクエストより前に中止する。
	voices, err := loadCast(os.Getenv("LISTENING_CAST_FILE"))
	if err != nil {
		return nil, err
	}
	for _, ep := range episodes {
		for i, line := range ep.Lines {
			if _, ok := voices[line.Speaker]; !ok {
				return nil, fmt.Errorf("%s line %d: unknown Fish speaker", ep.ID, i)
			}
		}
	}

	// サーバー設定の専用トークンを別ホストへ転送しない。
	base := strings.TrimRight(os.Getenv("LISTENING_TTS_URL"), "/")
	u, err := url.Parse(base)
	token := os.Getenv("TTS_LISTEN_TOKEN")
	if err != nil || u.Hostname() == "" || u.User != nil || len(token) < 20 ||
		(u.Scheme != "https" && !(u.Scheme == "http" && (u.Hostname() == "127.0.0.1" || u.Hostname() == "tts"))) {
		return nil, errors.New("invalid tts configuration")
	}
	client := recording.Client{
		Jobs:  base + "/internal/v1/tts/jobs",
		Token: token,
		HTTP: &http.Client{
			Timeout:       25 * time.Second,
			CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
		},
	}
	return func(ctx context.Context, id string, index int, line catalog.Line) ([]byte, error) {
		return client.Speak(ctx, line.JA, voices[line.Speaker])
	}, nil
}

// 台本と公開用 URL を検査してから一話ずつ処理する。
func main() {
	if len(os.Args) != 4 {
		log.Fatal("record script.json new-directory https://media.example/listening")
	}
	base, err := url.Parse(os.Args[3])
	if err != nil || base.Scheme != "https" || base.Hostname() == "" || base.User != nil ||
		base.RawQuery != "" || base.Fragment != "" {
		log.Fatal("invalid media base")
	}
	file, err := os.Open(os.Args[1])
	if err != nil {
		log.Fatal(err)
	}
	episodes, err := catalog.Load(file, false)
	file.Close()
	if err != nil {
		log.Fatal(err)
	}
	source, err := selectSource(episodes)
	if err != nil {
		log.Fatal(err)
	}

	// 出力先は新規作成し、全話の成功前には catalog.json を置かない。
	ctx, cancel := signal.NotifyContext(context.Background(), os.Interrupt)
	defer cancel()
	dir := os.Args[2]
	if err := os.Mkdir(dir, 0750); err != nil {
		log.Fatal(err)
	}
	for i, episode := range episodes {
		episodes[i], err = recording.Mix(ctx, episode, source, dir, os.Args[3])
		if err != nil {
			log.Fatal(err)
		}
	}
	data, err := json.MarshalIndent(episodes, "", "  ")
	if err != nil {
		log.Fatal(err)
	}
	if _, err := catalog.Load(strings.NewReader(string(data)), true); err != nil {
		log.Fatal(err)
	}
	tmp := filepath.Join(dir, "catalog.partial")
	if err := os.WriteFile(tmp, data, 0640); err != nil {
		log.Fatal(err)
	}
	if err := os.Rename(tmp, filepath.Join(dir, "catalog.json")); err != nil {
		log.Fatal(err)
	}
}
