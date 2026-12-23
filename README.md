# TranslaCat Listening

> 일본어 대화를 회차별로 제작하고, 자막에 맞춰 원하는 문장을 다시 들을 수 있도록 돕는 Go 서비스입니다.<br>
> 日本語の会話をエピソードごとに制作し、字幕に合わせて聞きたい台詞を聞き直せるようにする Go サービスです。

[개요 / 概要](#overview) · [구조 / 構成](#architecture) · [실행 / 起動](#setup) · [설정 / 設定](#configuration) · [API](#api) · [게시 / 配信](#publish) · [테스트 / テスト](#tests)

<a id="overview"></a>

## 1. 무엇을 할 수 있나요? / できること

팟캐스트, 듣기 쇼츠, 라디오는 같은 회차·대사 구조를 사용합니다. 각 발화에 화자, 일본어 원문, 읽는 법, 한국어 뜻과 시작·종료 시각을 연결합니다. 학습자는 한 문장을 보관하거나 다시 듣기에 추가할 수 있습니다. 두 표시는 서로 독립적입니다.

ポッドキャスト、リスニングショート、ラジオは共通のエピソードと台詞の構造を使います。話者、日本語の原文、読み方、韓国語訳、開始・終了時刻を発話ごとに記録します。お気に入りへの保存と聞き直しの指定は、それぞれ独立して変更できます。

- [Frontend](https://github.com/krumichan/CatPjt-TranslaCat-fe)에서 재생·자막·속도 조절을 담당합니다. [Core](https://github.com/krumichan/CatPjt-TranslaCat-be)가 사용자 인증과 내부 API 중계를 담당합니다.
- 再生・字幕表示・速度調整は Frontend が担当し、ユーザー認証と内部 API への中継は Core が担当します。
- 공개용 대화의 기본 목소리는 OpenAI Marin·Cedar입니다. Fish 1·2는 관리자 전용입니다. 소스 공개 범위에 음성 원본, 운영 음원, 모델, 계정 기록은 포함되지 않습니다.
- 公開用の会話には標準で OpenAI の Marin・Cedar を使います。Fish 1・2 は管理者専用です。参照音声、配信用音源、モデル、アカウントの記録は公開ソースに含みません。

<a id="architecture"></a>

## 2. 서비스 구조 / サービス構成

```mermaid
flowchart LR
    Script[Script + WAV] --> Record[cmd/record]
    Record --> Catalog[Study catalog]
    Record --> Media[Reviewed audio]
    Media --> Web[Frontend]
    Web --> Core
    Core --> API[cmd/listening]
    Catalog --> API
    API --> MySQL[(listening_mark)]
```

| 경로 / パス | 담당 / 役割 |
| --- | --- |
| `cmd/record` · `internal/recording` | 오프라인 녹음 조립, 자막 시각 계산 / オフラインでの音声結合、字幕時刻の計算 |
| `cmd/listening` · `internal/httpapi` | Gin 서버와 Core 요청 검증 / Gin サーバーと Core からのリクエスト検証 |
| `internal/catalog` | 원고·음원·대사 구간 검사 / 台本・音源・台詞区間の検査 |
| `internal/review` · `migrations` | 계정별 표시와 MySQL 스키마 / アカウントごとのマークと MySQL スキーマ |
| `content/starter.json` | 라디오·쇼츠·생활 대화·연속극 예제 / ラジオ・ショート・日常会話・連続ドラマのサンプル |
| `tools/radio` | 대화 연출, 후보 평가, 편집, 게시 전 검사 / 会話の演出、候補の評価、編集、配信前の検査 |

재생 요청은 합성을 시작하지 않습니다. 제작 도구만 신뢰된 원고와 녹음 파일을 읽습니다.<br>
再生リクエストで音声合成が始まることはありません。信頼済みの台本と録音ファイルは制作ツールが読み込みます。

<a id="setup"></a>

## 3. 로컬에서 시작하기 / ローカルでの起動

Go 1.25 이상이 필요합니다. 녹음 조립에는 FFmpeg, API 실행에는 별도의 테스트용 MySQL 스키마를 준비하세요.<br>
Go 1.25 以上を使用します。音声の結合には FFmpeg、API の起動にはテスト専用の MySQL スキーマが必要です。

```sh
mkdir -p out
go build -mod=readonly -o out/record ./cmd/record
go build -mod=readonly -o out/listening ./cmd/listening
```

### WAV로 회차 만들기 / WAV からエピソードを作成

`media/<episode-id>/000.wav`부터 대사 순서대로 파일을 놓고 긴 무음을 다듬습니다. 매번 새 출력 폴더를 사용하세요. 아래 예제의 URL은 실제 게시 전에 교체합니다.<br>
`media/<episode-id>/000.wav` から台詞順にファイルを配置し、前後の長い無音を取り除きます。毎回新しい出力先を使い、配信前に例示用 URL を置き換えてください。

```sh
LISTENING_WAV_DIR=./media ./out/record content/starter.json release-01 https://media.example.invalid/listening
```

- WAV 폴더를 지정하면 파일 누락 시 중단합니다. 24 kHz 모노 PCM으로 변환하고 대사 사이에 320 ms를 추가합니다. 샘플 수로 시각을 계산하고 회차별 AAC와 검증된 `catalog.json`을 생성합니다.
- WAV フォルダーを指定した場合、ファイルが足りなければ停止します。24 kHz モノラル PCM に変換し、台詞間に 320 ms の間隔を入れます。サンプル数から時刻を計算し、各話の AAC と検証済みの `catalog.json` を出力します。
- **비용 주의 / 課金に注意** — WAV 폴더를 생략하면 별도 TTS 설정을 사용하며 비용이 발생할 수 있습니다. Fish 녹음은 美奈와 蓮만 지원합니다. 다른 화자는 첫 합성 전에 거부합니다.<br>
  WAV フォルダーを省略すると、別途設定した TTS が使われ、料金が発生する場合があります。Fish 収録では美奈と蓮だけを受け付け、他の話者は合成前に検出します。

### 내부 API 실행 / 内部 API の起動

테스트 DB에 [001_listening.sql](migrations/001_listening.sql)을 적용합니다. 런타임 계정에는 DDL 권한을 주지 않습니다. 아래 설정을 안전하게 주입한 다음 실행하세요.<br>
テスト DB に [001_listening.sql](migrations/001_listening.sql) を適用します。実行用アカウントには DDL 権限を与えません。次の設定を安全に渡してから起動してください。

```sh
LISTENING_ADDR=127.0.0.1:8097 LISTENING_CATALOG=release-01/catalog.json ./out/listening
# 別の端末 / 다른 터미널
curl -fsS http://127.0.0.1:8097/healthz
```

<a id="configuration"></a>

## 4. 환경 설정 / 環境設定

| 변수 / 変数 | 사용 범위 / 用途 |
| --- | --- |
| `LISTENING_ADDR` | 내부 수신 주소, 기본값 `:8097` / 内部待受アドレス、既定値 `:8097` |
| `LISTENING_DSN` | 인증서를 검증하는 MySQL 연결 / 証明書を検証する MySQL 接続 |
| `LISTENING_CORE_TOKEN` | Core 전용 무작위 비밀값, 32자 이상 / Core 専用のランダムな秘密値、32 文字以上 |
| `LISTENING_CATALOG` | 읽기 전용 학습 목록 경로 / 読み取り専用の学習用カタログ |
| `LISTENING_PREVIEW` | 개발 중에만 `1`과 `content/starter.json` 사용 / 開発時だけ `1` と `content/starter.json` を併用 |
| `OCI_MYSQL_CA_FILE` · `OCI_MYSQL_LEAF_SHA256` | OCI 전용 CA와 서버 인증서 지문, DSN에 `tls=true` 지정 / OCI 専用 CA とサーバー証明書の指紋、DSN に `tls=true` を指定 |
| `LISTENING_WAV_DIR` | 사전 녹음 폴더 / 収録済み WAV ディレクトリ |
| `LISTENING_TTS_URL` · `TTS_LISTEN_TOKEN` | TTS를 사용하는 제작 작업에만 주입 / TTS を使う収録ジョブだけに渡す |

OCI 연결은 공개 CA 체인, 유효 기간, 용도, 서버 인증서의 DER SHA-256을 검사합니다. 교체 전에 발급자와 새 지문을 확인하고 연결 풀을 다시 여세요.<br>
OCI 接続では公開 CA チェーン、有効期間、用途、サーバー証明書の DER SHA-256 を検証します。更新時は発行者と新しい指紋を確認してから接続プールを再作成してください。

<a id="api"></a>

## 5. 내부 API / 内部 API

`/healthz` 외에는 Core 인증과 검증된 사용자 ID가 필요합니다. 아래 상대 경로의 공통 접두사는 `/internal/v1/listening`입니다.<br>
`/healthz` 以外は Core の認証と検証済みのユーザー ID が必要です。以下の共通プレフィックスは `/internal/v1/listening` です。

| 요청 / リクエスト | 동작 / 処理 |
| --- | --- |
| `GET /catalog` | 학습 가능한 회차와 자막 / 学習できるエピソードと字幕 |
| `GET /marks` | 현재 계정의 유효한 표시 / 現在のアカウントの有効なマーク |
| `PUT /marks` | 한 표시의 최종 상태 지정 / 一つのマークの状態を指定 |
| `DELETE /marks` | 현재 계정의 모든 표시 삭제 / 現在のアカウントのマークを全件削除 |

```json
{"episode":"radio-milk","line":0,"kind":"saved","enabled":true}
```

`line`은 0부터 시작합니다. `kind`는 `saved` 또는 `rewind`입니다. 대사 순서나 의미를 바꾸면 새 회차 ID를 부여합니다. 음성판마다 시각이 달라질 수 있으므로 학습 목록과 대사가 일치하는지 확인합니다.<br>
`line` は 0 始まり、`kind` は `saved` または `rewind` です。台詞の順序や意味を変える場合は新しいエピソード ID を付けます。音声版によって時刻が異なるため、学習用カタログとの一致を確認します。

<a id="publish"></a>

## 6. 게시 전 확인 / 配信前の確認

1. 원고와 음성 사용 권한, 화자 동의를 확인합니다. / 台本と音声の利用権、話者の同意を確認します。
2. `tools/radio/mac_day.py`로 준비한 후보는 `verified-release.json`의 지문과 실제 파일을 대조합니다. 기존 목록이 변경되었으면 다시 검증합니다. / 候補のファイルと検証記録のハッシュを照合します。既存のカタログが変わった場合は再検証します。
3. `release/standard`만 공개하며 `release/study.json`은 내부 학습용으로 사용합니다. `release/fish`의 목록과 음원은 요청마다 관리자 권한을 검사합니다. / 公開対象は `release/standard` のみです。学習用の `release/study.json` は内部で使い、`release/fish` の一覧と音源は毎回管理者権限を確認します。
4. 모바일에서 구간 재생과 자막 동기화를 확인합니다. / モバイルで Range 再生と字幕の同期を確認します。

<a id="tests"></a>

## 7. 테스트와 문제 해결 / テストとトラブルシューティング

```sh
go test -mod=readonly ./...
```

- **400** — 회차 ID, 대사 번호, 표시 종류와 필수 필드를 확인합니다. / エピソード ID、台詞番号、マークの種類と必須項目を確認します。
- **401** — Core의 서비스 인증과 사용자 식별 전달을 확인합니다. / Core のサービス認証とユーザー識別情報の引き渡しを確認します。
- **503** — DB 연결, 스키마, 인증서 상태를 점검합니다. / DB 接続、スキーマ、証明書を確認します。
- **자막 불일치 / 字幕のずれ** — 음원과 목록이 같은 판에서 생성됐는지 확인합니다. / 音源とカタログが同じ版から生成されたか確認します。
