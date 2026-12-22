// Package recording は専用バッチで台詞を合成し、公開用の音源を作る。
package recording

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"regexp"
	"time"
)

// Client は転送先を固定した収録専用の TTS クライアント。
type Client struct {
	Jobs  string
	Token string
	HTTP  *http.Client
}

type job struct {
	ID    string `json:"job_id"`
	State string `json:"state"`
}

var jobID = regexp.MustCompile("^[a-f0-9]{32}$")

// ジョブの取得と音声の取得で同じ上限と認証を使う。
func (c Client) request(ctx context.Context, path string, payload []byte) ([]byte, error) {
	method := http.MethodGet
	if payload != nil {
		method = http.MethodPost
	}
	req, err := http.NewRequestWithContext(ctx, method, c.Jobs+path, bytes.NewReader(payload))
	if err != nil {
		return nil, err
	}
	req.Header.Set("Authorization", "Bearer "+c.Token)
	if payload != nil {
		req.Header.Set("Content-Type", "application/json")
		req.Header.Set("Idempotency-Key", fmt.Sprintf("listen-%x", sha256.Sum256(payload)))
	}

	// 認証情報・失敗時のレスポンス本文は出力しない。
	resp, err := c.HTTP.Do(req)
	if err != nil {
		return nil, errors.New("tts unavailable")
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK && resp.StatusCode != http.StatusAccepted {
		return nil, fmt.Errorf("tts status %d", resp.StatusCode)
	}
	const limit = 8 << 20
	data, err := io.ReadAll(io.LimitReader(resp.Body, limit+1))
	if err != nil || len(data) > limit {
		return nil, errors.New("invalid tts response")
	}
	return data, nil
}

// Speak は同じ台詞の受付を再利用し、完了した WAV だけを返す。
func (c Client) Speak(ctx context.Context, text, voice string) ([]byte, error) {
	ctx, cancel := context.WithTimeout(ctx, 5*time.Minute)
	defer cancel()
	payload, err := json.Marshal(map[string]string{
		"text": text, "voice": voice, "language": "ja", "mode": "batch",
	})
	if err != nil {
		return nil, err
	}

	// 受付後の再送は行わず、同じジョブだけを監視する。
	var path string
	for {
		data, err := c.request(ctx, path, payload)
		if err != nil {
			return nil, err
		}
		var state job
		if json.Unmarshal(data, &state) != nil || !jobID.MatchString(state.ID) ||
			(path != "" && path != "/"+state.ID) {
			return nil, errors.New("invalid job")
		}
		path = "/" + state.ID
		payload = nil
		switch state.State {
		case "succeeded":
			return c.request(ctx, path+"/audio", nil)
		case "queued", "running":
			select {
			case <-ctx.Done():
				return nil, ctx.Err()
			case <-time.After(time.Second):
			}
		default:
			return nil, errors.New("synthesis failed")
		}
	}
}
