package recording

import (
	"context"
	"io"
	"net/http"
	"net/http/httptest"
	"testing"
)

// TestSpeak は外部への送信なしで認証と完了済みジョブの音声回収を確認する。
func TestSpeak(t *testing.T) {
	// 準備
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer test" {
			w.WriteHeader(401)
			return
		}
		if r.Method == "POST" && r.Header.Get("Idempotency-Key") != "" {
			io.WriteString(w, `{"job_id":"1234567890abcdef1234567890abcdef","state":"succeeded"}`)
			return
		}
		if r.URL.Path == "/1234567890abcdef1234567890abcdef/audio" {
			io.WriteString(w, "wave")
			return
		}
		w.WriteHeader(400)
	}))
	defer server.Close()

	// 実行
	client := Client{Jobs: server.URL, Token: "test", HTTP: server.Client()}
	data, err := client.Speak(context.Background(), "こんにちは", "test")

	// 検証
	if err != nil || string(data) != "wave" {
		t.Fatalf("%q %v", data, err)
	}
}
