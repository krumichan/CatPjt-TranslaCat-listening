package recording

import (
	"bytes"
	"context"
	"crypto/sha256"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"

	"github.com/KrumiChan/CatPjt-TranslaCat-listening/internal/catalog"
)

// Source は台詞ごとに許諾済み録音または合成音声を返す。
type Source func(context.Context, string, int, catalog.Line) ([]byte, error)

// Mix は実際の標本数から台詞時刻を測り、全台詞が揃ってから一度だけ圧縮する。
func Mix(ctx context.Context, ep catalog.Episode, source Source, dir, base string) (catalog.Episode, error) {
	ep.Lines = append([]catalog.Line(nil), ep.Lines...)
	raw, err := os.CreateTemp(dir, "*.pcm")
	if err != nil {
		return ep, err
	}
	defer os.Remove(raw.Name())
	defer raw.Close()

	// 24 kHz 16 bit モノラル。無音も次の台詞の開始時刻に含める。
	const bytesPerMS = 48
	position := 0
	for i, line := range ep.Lines {
		wav, err := source(ctx, ep.ID, i, line)
		if err != nil {
			return ep, fmt.Errorf("%s line %d: %w", ep.ID, i, err)
		}
		cmd := exec.CommandContext(ctx, "ffmpeg", "-v", "error", "-xerror", "-f", "wav", "-i", "pipe:0",
			"-ac", "1", "-ar", "24000", "-f", "s16le", "pipe:1")
		cmd.Stdin = bytes.NewReader(wav)
		pcm, err := cmd.Output()
		if err != nil || len(pcm) < bytesPerMS*60 || len(pcm) > bytesPerMS*120000 {
			return ep, fmt.Errorf("invalid audio %s line %d", ep.ID, i)
		}
		ep.Lines[i].StartMS = position / bytesPerMS
		if _, err := raw.Write(pcm); err != nil {
			return ep, err
		}
		position += len(pcm)
		ep.Lines[i].EndMS = position / bytesPerMS
		if _, err := raw.Write(make([]byte, bytesPerMS*320)); err != nil {
			return ep, err
		}
		position += bytesPerMS * 320
	}

	// 同じ ID の再収録で古い URL の内容を変更しない。
	if err := raw.Close(); err != nil {
		return ep, err
	}
	tmp := raw.Name() + ".m4a"
	defer os.Remove(tmp)
	cmd := exec.CommandContext(ctx, "ffmpeg", "-v", "error", "-f", "s16le", "-ar", "24000", "-ac", "1",
		"-i", raw.Name(), "-c:a", "aac", "-b:a", "48k", "-movflags", "+faststart", tmp)
	if err := cmd.Run(); err != nil {
		return ep, err
	}
	audio, err := os.ReadFile(tmp)
	if err != nil {
		return ep, err
	}
	name := fmt.Sprintf("%s-%x.m4a", ep.ID, sha256.Sum256(audio))
	ep.Audio = strings.TrimRight(base, "/") + "/" + name
	return ep, os.Rename(tmp, filepath.Join(dir, name))
}
