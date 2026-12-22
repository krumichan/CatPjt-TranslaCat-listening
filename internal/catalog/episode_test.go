package catalog

import (
	"os"
	"strings"
	"testing"
)

// TestLoad は未収録目録を本番設定で受け入れないことを確認する。
func TestLoad(t *testing.T) {
	// 準備
	data, err := os.ReadFile("../../content/starter.json")
	if err != nil {
		t.Fatal(err)
	}

	// 実行
	episodes, err := Load(strings.NewReader(string(data)), false)
	_, releaseErr := Load(strings.NewReader(string(data)), true)

	// 検証
	if err != nil || len(episodes) < 8 || releaseErr == nil {
		t.Fatalf("preview %d %v, release %v", len(episodes), err, releaseErr)
	}
}
