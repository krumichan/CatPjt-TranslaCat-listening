// Package review は本人が明示的に保存した台詞だけを管理する。
package review

import (
	"context"
	"errors"
	"time"
)

// Mark は現在の教材リビジョン内で一意な台詞と復習区分を表す。
type Mark struct {
	Episode string `json:"episode"`
	Line    int    `json:"line"`
	Kind    string `json:"kind"`
}

// Store は認証済み所有者で必ず絞り込む保存境界。
type Store interface {
	List(ctx context.Context, owner int64) ([]Mark, error)
	Set(ctx context.Context, owner int64, mark Mark, enabled bool) error
	Clear(ctx context.Context, owner int64) error
}

// Service は公開中の台詞数と保存先を共有する。
type Service struct {
	Counts map[string]int
	Store  Store
}

// ErrInvalid は存在しない台詞または未対応の操作を示す。
var ErrInvalid = errors.New("invalid mark")

// 公開終了した教材は返さないが全消去の対象に残す。
func (s Service) valid(m Mark) bool {
	return m.Line >= 0 && m.Line < s.Counts[m.Episode] && (m.Kind == "saved" || m.Kind == "rewind")
}

// List は現在参照できる本人の記録だけを返す。
func (s Service) List(ctx context.Context, owner int64) ([]Mark, error) {
	if owner < 1 {
		return nil, ErrInvalid
	}

	// 保存元の配列を書き換えず、空の場合にも JSON の配列を返す。
	ctx, cancel := context.WithTimeout(ctx, 2*time.Second)
	defer cancel()
	items, err := s.Store.List(ctx, owner)
	if err != nil {
		return nil, err
	}
	out := make([]Mark, 0, len(items))
	for _, item := range items {
		if s.valid(item) {
			out = append(out, item)
		}
	}
	return out, nil
}

// Set は所有者と教材を検査し再送しても同じ状態にする。
func (s Service) Set(ctx context.Context, owner int64, mark Mark, enabled bool) error {
	if owner < 1 || !s.valid(mark) {
		return ErrInvalid
	}

	ctx, cancel := context.WithTimeout(ctx, 2*time.Second)
	defer cancel()
	return s.Store.Set(ctx, owner, mark, enabled)
}

// Clear は指定本人の全記録を削除する。
func (s Service) Clear(ctx context.Context, owner int64) error {
	if owner < 1 {
		return ErrInvalid
	}

	ctx, cancel := context.WithTimeout(ctx, 2*time.Second)
	defer cancel()
	return s.Store.Clear(ctx, owner)
}
