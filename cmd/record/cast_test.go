package main

import (
	"os"
	"path/filepath"
	"testing"

	"github.com/KrumiChan/CatPjt-TranslaCat-listening/internal/catalog"
)

// TestCastOverride は収録前の全話検査と持込 WAV の独立性を確認する。
func TestCastOverride(t *testing.T) {
	// 準備
	path := filepath.Join(t.TempDir(), "cast.json")
	if err := os.WriteFile(path, []byte(`[{"speaker":"葵","voice":"fish-audio-02"}]`), 0600); err != nil {
		t.Fatal(err)
	}
	t.Setenv("LISTENING_CAST_FILE", path)
	t.Setenv("LISTENING_WAV_DIR", "")
	t.Setenv("LISTENING_TTS_URL", "https://example.invalid")
	t.Setenv("TTS_LISTEN_TOKEN", "test-only-listening-voice")
	episodes := []catalog.Episode{
		{ID: "first", Lines: []catalog.Line{{Speaker: "葵"}}},
		{ID: "last", Lines: []catalog.Line{{Speaker: "美奈"}}},
	}

	// 実行。実際の合成は呼ばない。
	voices, err := loadCast(path)
	_, valid := selectSource(episodes[:1])
	_, missing := selectSource(episodes)
	t.Setenv("LISTENING_WAV_DIR", t.TempDir())
	t.Setenv("LISTENING_CAST_FILE", path+".missing")
	_, local := selectSource(episodes)

	// 検証
	if err != nil || voices["葵"] != "fish-audio-02" || valid != nil || missing == nil || local != nil {
		t.Fatal("cast override, preflight or local recording failed")
	}
}

// TestInvalidCast は誤設定で既定の配役による収録を開始しないことを確認する。
func TestInvalidCast(t *testing.T) {
	path := filepath.Join(t.TempDir(), "cast.json")
	for _, data := range []string{
		`[]`, `null`, `{`, `[{"speaker":" ","voice":"fish-audio-01"}]`,
		`[{"speaker":"葵","voice":"unknown"}]`,
		`[{"speaker":"葵","voice":"fish-audio-01"},{"speaker":"葵","voice":"fish-audio-02"}]`,
	} {
		// 準備
		if err := os.WriteFile(path, []byte(data), 0600); err != nil {
			t.Fatal(err)
		}

		// 実行・検証
		if _, err := loadCast(path); err == nil {
			t.Fatalf("unexpected valid cast: %s", data)
		}
	}
}
