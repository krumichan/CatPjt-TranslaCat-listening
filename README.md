# TranslaCat Listening

일본어 대본을 회차별 음원으로 만들고, 대사 시각과 학습자의 보관·복습 표시를 제공한다.

- `cmd/record`는 신뢰된 원고와 녹음 파일을 처리하는 오프라인 명령이다. 서버에서 사용자 요청으로 합성을 시작하지 않는다.
- `cmd/listening`은 Gin 기반 내부 서버다. Core가 검증한 사용자 요청만 처리한다.
- `internal/catalog`, `internal/recording`, `internal/review`에 각 기능의 규칙과 저장 구현을 모았다.
- `content/starter.json`에 라디오, 쇼츠, 생활 대화, 연속극의 일본어·한국어 원고와 읽는 법을 담았다.

## 사전 준비

Go 1.25 이상과 FFmpeg를 사용한다. 녹음 도구와 API를 별도로 빌드한다.

```sh
go test -mod=readonly ./...
mkdir -p out
go build -mod=readonly -o out/record ./cmd/record
go build -mod=readonly -o out/listening ./cmd/listening
```

## 음원 준비

이미 녹음한 자료가 있으면 `LISTENING_WAV_DIR` 아래에 `<episode-id>/000.wav`부터 대사 순서대로 놓는다. 각 대사의 앞뒤 긴 무음을 제거한다. 제삼자 자료는 배포 권한과 화자 동의를 확인한 뒤 사용한다. 파일이 누락되면 실패하며 외부 합성을 호출하지 않는다.

```sh
LISTENING_WAV_DIR=./media ./out/record content/starter.json release-01 https://media.example.invalid/listening
```

녹음 폴더를 지정하지 않으면 별도로 구성한 공용 TTS가 Fish Audio를 사용한다. 이 경로는 비용이 발생한다. `LISTENING_TTS_URL`과 전용 `TTS_LISTEN_TOKEN`은 녹음 작업에만 주입한다. 서버의 Fish 설정은 공용 TTS가 관리한다. 참조 ID와 API 키는 원고나 웹에 입력하지 않는다.

- 美奈는 `fish-audio-01`, 蓮은 `fish-audio-02`를 쓴다. Fish 수록 시 전체 대본에서 두 사람 외의 화자가 발견되면 첫 합성 전에 회차와 대사 번호를 출력하고 중단한다. 대사 번호는 0부터 시작한다.
- 대본에서 회차 ID는 변경하지 않는 리비전 식별자다. 기존 대사 순서를 바꾸거나 뜻을 바꾸면 새 ID를 부여한다.
- 예시 URL은 실제 배포용 미디어 주소로 바꾼다. 대상 디렉터리는 매번 새로 지정한다.
- 모든 WAV를 24 kHz 모노 PCM으로 변환하고 대사 사이에 320 ms를 넣는다. 표본 수로 자막 시간을 계산하고 회차당 AAC 한 파일로 인코딩한다.
- 공개 전 검수한 음원만 해당 URL로 올린다. 업로드와 Range 재생 확인 후 완성된 `catalog.json`을 API에 읽기 전용으로 연결한다. 원고와 개인 기록은 미디어 버킷에 두지 않는다.

## 내부 API

별도 테스트 스키마에 `migrations/001_listening.sql`을 적용한다. 런타임에는 테이블 생성 권한을 주지 않는다. `LISTENING_DSN`에는 서버 인증서를 검증하는 MySQL DSN을, `LISTENING_CORE_TOKEN`에는 Core 전용의 32자 이상 무작위 값을 주입한다. `LISTENING_CATALOG`은 완성된 목록의 경로다. 서비스는 내부 8097 포트에서 기동한다.

도쿄에서는 `LISTENING_ADDR=127.0.0.1:8097`로 제한한다. OCI MySQL 전용 연결은 DSN의 `tls=true`와 `OCI_MYSQL_CA_FILE`, `OCI_MYSQL_LEAF_SHA256`을 함께 지정한다. 서버 인증서의 DER SHA-256과 전용 CA 체인, 유효 기간과 용도를 검사한다. CA 파일에는 공개 인증서만 담고 서비스에서 읽기 전용으로 연결한다. 인증서 교체 전에 새 지문과 발급자를 확인하고 연결 풀을 다시 연다.

개발 중 브라우저 음성으로 대본을 확인할 때만 `LISTENING_PREVIEW=1`과 `LISTENING_CATALOG=content/starter.json`을 함께 사용한다. 일본어 합성을 지원하는 기기에서 웹으로 확인한다. 모바일은 준비된 HTTPS 음원을 사용한다.

## 일일 라디오 배포 후보

맥미니의 `tools/radio/mac_day.py`는 원고 확인, 새 녹음 평가, 기존 후보 재검증을 분리한다. 평가가 끝나면 `verified-release.json`의 두 카탈로그와 학습 목록 지문을 실제 파일과 대조한다. 이전 카탈로그 지문이 현재 운영본과 달라졌거나 성공 기록이 없으면 게시를 보류한다. `release/standard`만 공개 웹에 반영하고, `release/study.json`은 내부 서버의 학습 목록으로 사용한다. `release/fish`는 권한을 다시 검사하는 관리자 전용 인입에서만 제공한다.

운영 배치와 검증 기록은 중앙 문서 저장소의 `repositories/listening/docs`에서 관리한다.
