// Package httpapi は Core 経由の認証済みリクエストだけを受け付ける。
package httpapi

import (
	"crypto/subtle"
	"errors"
	"net/http"
	"strconv"

	"github.com/gin-gonic/gin"

	"github.com/KrumiChan/CatPjt-TranslaCat-listening/internal/catalog"
	"github.com/KrumiChan/CatPjt-TranslaCat-listening/internal/review"
)

type update struct {
	Episode string `json:"episode"`
	Line    *int   `json:"line"`
	Kind    string `json:"kind"`
	Enabled *bool  `json:"enabled"`
}

// Router は秘密値やユーザー情報をアクセスログに出さない内部 API を構成する。
func Router(token string, episodes []catalog.Episode, store review.Store) http.Handler {
	// 参照可能な台詞を公開中の目録に限定する。
	counts := make(map[string]int)
	for _, ep := range episodes {
		counts[ep.ID] = len(ep.Lines)
	}
	service := review.Service{Counts: counts, Store: store}
	router := gin.New()
	router.GET("/healthz", func(c *gin.Context) { c.Status(http.StatusOK) })

	// 認証が完了した後だけ保存先とリクエスト本文を使う。
	group := router.Group("/internal/v1/listening", authorize(token))
	group.GET("/catalog", func(c *gin.Context) { c.JSON(http.StatusOK, episodes) })
	group.GET("/marks", func(c *gin.Context) {
		items, err := service.List(c.Request.Context(), c.GetInt64("owner"))
		reply(c, items, err)
	})
	group.PUT("/marks", func(c *gin.Context) {
		c.Request.Body = http.MaxBytesReader(c.Writer, c.Request.Body, 1024)
		var body update
		if c.ShouldBindJSON(&body) != nil || body.Line == nil || body.Enabled == nil {
			c.AbortWithStatus(http.StatusBadRequest)
			return
		}

		mark := review.Mark{Episode: body.Episode, Line: *body.Line, Kind: body.Kind}
		err := service.Set(c.Request.Context(), c.GetInt64("owner"), mark, *body.Enabled)
		reply(c, true, err)
	})
	group.DELETE("/marks", func(c *gin.Context) {
		reply(c, true, service.Clear(c.Request.Context(), c.GetInt64("owner")))
	})
	return router
}

// Core 専用トークンを照合してから本人 ID をリクエストに束縛する。
func authorize(token string) gin.HandlerFunc {
	return func(c *gin.Context) {
		c.Header("Cache-Control", "no-store")
		h := c.Request.Header
		owner, err := strconv.ParseInt(h.Get("X-Listening-Owner"), 10, 64)
		if len(token) < 32 || len(h.Values("Authorization")) != 1 ||
			subtle.ConstantTimeCompare([]byte(h.Get("Authorization")), []byte("Bearer "+token)) != 1 ||
			len(h.Values("X-Listening-Owner")) != 1 || err != nil || owner <= 0 {
			c.AbortWithStatus(http.StatusUnauthorized)
			return
		}

		c.Set("owner", owner)
		c.Next()
	}
}

// 保存エラーでは内部 DB の詳細を返さない。
func reply(c *gin.Context, value any, err error) {
	switch {
	case errors.Is(err, review.ErrInvalid):
		c.Status(http.StatusBadRequest)
	case err != nil:
		c.Status(http.StatusServiceUnavailable)
	default:
		c.JSON(http.StatusOK, value)
	}
}
