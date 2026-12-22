package httpapi

import (
	"context"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/KrumiChan/CatPjt-TranslaCat-listening/internal/catalog"
	"github.com/KrumiChan/CatPjt-TranslaCat-listening/internal/review"
)

type memory map[int64]review.Mark

// 本人の一件だけを返すテスト用保存先。
func (m memory) List(ctx context.Context, owner int64) ([]review.Mark, error) {
	return []review.Mark{m[owner]}, nil
}

// テスト用に区分を保存する。
func (m memory) Set(ctx context.Context, owner int64, item review.Mark, enabled bool) error {
	if enabled {
		m[owner] = item
	} else {
		delete(m, owner)
	}
	return nil
}

// テスト用に本人のデータを削除する。
func (m memory) Clear(ctx context.Context, owner int64) error {
	delete(m, owner)
	return nil
}

// TestIsolation は認証、台詞範囲と所有者の分離を確認する。
func TestIsolation(t *testing.T) {
	// 準備
	token := strings.Repeat("a", 32)
	router := Router(token, []catalog.Episode{{ID: "ep", Lines: []catalog.Line{{JA: "音"}}}}, memory{})
	item := `{"episode":"ep","line":0,"kind":"rewind","enabled":true}`
	cases := []struct {
		method, owner, body string
		status              int
		contains            string
	}{
		{"GET", "", "", 401, ""},
		{"PUT", "3", strings.Replace(item, ":0", ":1", 1), 400, ""},
		{"PUT", "3", item, 200, "true"},
		{"GET", "4", "", 200, "[]"},
		{"DELETE", "4", "", 200, "true"},
		{"GET", "3", "", 200, "rewind"},
		{"DELETE", "3", "", 200, "true"},
		{"GET", "3", "", 200, "[]"},
	}
	for _, tc := range cases {
		// 実行
		req := httptest.NewRequest(tc.method, "/internal/v1/listening/marks", strings.NewReader(tc.body))
		req.Header.Set("Authorization", "Bearer "+token)
		req.Header.Set("X-Listening-Owner", tc.owner)
		rec := httptest.NewRecorder()
		router.ServeHTTP(rec, req)

		// 検証
		if rec.Code != tc.status || !strings.Contains(rec.Body.String(), tc.contains) {
			t.Fatalf("%s %s: %d %s", tc.method, tc.owner, rec.Code, rec.Body.String())
		}
	}
}
