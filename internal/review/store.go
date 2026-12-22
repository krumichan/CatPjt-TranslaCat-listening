package review

import (
	"context"
	"database/sql"
)

// SQLStore は Listening 専用スキーマ内に台詞の参照だけを保存する。
type SQLStore struct {
	DB *sql.DB
}

// List は新しい記録から返す。
func (s SQLStore) List(ctx context.Context, owner int64) ([]Mark, error) {
	rows, err := s.DB.QueryContext(ctx,
		"SELECT episode_id, line_no, kind FROM listening_mark WHERE owner_id=? ORDER BY created_at DESC", owner)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	// 途中の読み出し失敗時は部分結果を破棄する。
	var marks []Mark
	for rows.Next() {
		var m Mark
		if err := rows.Scan(&m.Episode, &m.Line, &m.Kind); err != nil {
			return nil, err
		}
		marks = append(marks, m)
	}
	return marks, rows.Err()
}

// Set は指定区分だけを登録または解除する。
func (s SQLStore) Set(ctx context.Context, owner int64, mark Mark, enabled bool) error {
	query := "DELETE FROM listening_mark WHERE owner_id=? AND episode_id=? AND line_no=? AND kind=?"
	if enabled {
		query = "INSERT INTO listening_mark (owner_id,episode_id,line_no,kind) VALUES (?,?,?,?) " +
			"ON DUPLICATE KEY UPDATE kind=VALUES(kind)"
	}
	_, err := s.DB.ExecContext(ctx, query, owner, mark.Episode, mark.Line, mark.Kind)
	return err
}

// Clear は公開終了分も含めて本人の記録を消去する。
func (s SQLStore) Clear(ctx context.Context, owner int64) error {
	_, err := s.DB.ExecContext(ctx, "DELETE FROM listening_mark WHERE owner_id=?", owner)
	return err
}
