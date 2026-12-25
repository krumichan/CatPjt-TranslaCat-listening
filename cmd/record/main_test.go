package main

import (
	"testing"

	"github.com/KrumiChan/CatPjt-TranslaCat-listening/internal/catalog"
)

// TestSelectSource は最終話の誤記も有料リクエスト前に拒否し、持込録音では許可する。
func TestSelectSource(t *testing.T) {
	// 準備
	t.Setenv("LISTENING_WAV_DIR", "")
	t.Setenv("LISTENING_CAST_FILE", "")
	t.Setenv("LISTENING_TTS_URL", "https://example.invalid")
	t.Setenv("TTS_LISTEN_TOKEN", "test-only-listening-voice")
	episodes := []catalog.Episode{
		{ID: "first", Lines: []catalog.Line{{Speaker: "美奈"}, {Speaker: "蓮"}}},
		{ID: "last", Lines: []catalog.Line{{Speaker: "美奈"}, {Speaker: "未登録"}}},
	}

	// 実行
	_, ok := selectSource(episodes[:1])
	source, invalid := selectSource(episodes)
	t.Setenv("LISTENING_WAV_DIR", t.TempDir())
	_, local := selectSource(episodes)

	// 検証
	if ok != nil || local != nil || source != nil || invalid == nil ||
		invalid.Error() != "last line 1: unknown Fish speaker" {
		t.Fatalf("valid %v, local %v, unknown %v", ok, local, invalid)
	}
}
