package main

import (
	_ "embed"
	"encoding/json"
	"errors"
	"os"
	"strings"
)

//go:embed default_cast.json
var defaultCast []byte

// 作品の配役を読み込む。指定された配役に誤りがあれば既定の配役に戻さず中止する。
func loadCast(path string) (map[string]string, error) {
	data := defaultCast
	if path != "" {
		content, err := os.ReadFile(path)
		if err != nil {
			return nil, err
		}
		data = content
	}

	// 過去の公開済み話者を自動で追加しない。収録対象の全員をこの作品で明示する。
	var rows []struct {
		Speaker string `json:"speaker"`
		Voice   string `json:"voice"`
	}
	if err := json.Unmarshal(data, &rows); err != nil || len(rows) == 0 {
		return nil, errors.New("invalid listening cast")
	}

	// 課金前に話者の重複と listen 専用の音声プロファイルを確認する。
	voices := make(map[string]string, len(rows))
	for _, row := range rows {
		if row.Speaker == "" || strings.TrimSpace(row.Speaker) != row.Speaker || voices[row.Speaker] != "" ||
			(row.Voice != "fish-audio-01" && row.Voice != "fish-audio-02") {
			return nil, errors.New("invalid listening speaker or voice")
		}
		voices[row.Speaker] = row.Voice
	}
	return voices, nil
}
