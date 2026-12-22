// Package catalog は公開前の台本と配信用の音声時刻を検査する。
package catalog

import (
	"encoding/json"
	"errors"
	"io"
	"net/url"
	"regexp"
	"strings"
	"unicode/utf8"
)

// Episode は一つの音源とその順序付き台詞を表す。
type Episode struct {
	ID    string `json:"id"`
	Kind  string `json:"kind"`
	Title string `json:"title"`
	Level string `json:"level"`
	Slot  string `json:"slot,omitempty"`
	Audio string `json:"audio,omitempty"`
	Lines []Line `json:"lines"`
}

// Line は話者、対訳、読みと音声ファイル内の半開区間を持つ。
type Line struct {
	Speaker string `json:"speaker"`
	JA      string `json:"ja"`
	KO      string `json:"ko"`
	Reading string `json:"reading"`
	Term    string `json:"term,omitempty"`
	Note    string `json:"note,omitempty"`
	StartMS int    `json:"startMs"`
	EndMS   int    `json:"endMs"`
}

var slug = regexp.MustCompile("^[a-z][a-z0-9-]{1,47}$")
var kinds = map[string]bool{"radio": true, "shorts": true, "drama": true, "world": true}

// Load は未収録の台本または全話収録済みの目録を読み、不完全な公開単位を拒否する。
func Load(input io.Reader, published bool) ([]Episode, error) {
	// 形式の取り違えと余分な JSON を先に拒否する。
	var episodes []Episode
	decoder := json.NewDecoder(input)
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&episodes); err != nil {
		return nil, err
	}
	if len(episodes) == 0 || decoder.Decode(new(any)) != io.EOF {
		return nil, errors.New("invalid catalog")
	}

	// ID は保存済みの台詞番号と組み合わせるため重複させない。
	seen := make(map[string]bool)
	for _, ep := range episodes {
		if !slug.MatchString(ep.ID) || seen[ep.ID] || !kinds[ep.Kind] ||
			ep.Title == "" || ep.Level == "" || len(ep.Lines) == 0 || len(ep.Lines) > 1000 {
			return nil, errors.New("invalid episode")
		}
		seen[ep.ID] = true
		if published {
			u, err := url.Parse(ep.Audio)
			if err != nil || u.Scheme != "https" || u.Hostname() == "" || u.User != nil {
				return nil, errors.New("invalid audio URL")
			}
		} else if ep.Audio != "" {
			return nil, errors.New("unexpected audio")
		}

		// 各台詞の長さ、説明対象、音声の順序を確定する。
		end := 0
		for _, line := range ep.Lines {
			if line.Speaker == "" || strings.TrimSpace(line.JA) == "" || line.KO == "" ||
				line.Reading == "" || utf8.RuneCountInString(line.JA) > 160 ||
				(line.Note == "") != (line.Term == "") || !strings.Contains(line.JA, line.Term) {
				return nil, errors.New("invalid line in " + ep.ID)
			}
			if published && (line.StartMS < end || line.EndMS <= line.StartMS || line.EndMS > 7200000) {
				return nil, errors.New("invalid timing in " + ep.ID)
			}
			if !published && (line.StartMS != 0 || line.EndMS != 0) {
				return nil, errors.New("unexpected timing")
			}
			end = line.EndMS
		}
	}
	return episodes, nil
}
