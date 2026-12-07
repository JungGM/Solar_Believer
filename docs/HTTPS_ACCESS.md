# 다른 컴퓨터에서 HTTPS로 접속하기

## 현재 고정 주소: Tailscale Funnel (2026-12-07)

**https://solar-believer.taild248cf.ts.net**

서버 기기 이름을 `solar-believer`로 설정하고, Tailscale Funnel이
`http://127.0.0.1:3000`의 웹 프록시로 연결되도록 구성했다.
방문자는 Tailscale 설치나 로그인 없이 접속한다. 서버와 PostgreSQL은 기존 PC에 있다.
이 기기 등록과 네트워크 DNS 이름을 유지하면 터널 재시작 후에도 같은 주소를 사용한다.
서버 PC의 전원·인터넷·Docker 및 Tailscale 서비스는 계속 실행되어야 한다.

```powershell
# 기존 컨테이너가 설치된 서버 PC에서 실행
docker desktop start
docker start solar-db-postgres solar-web-backend solar-web-frontend
& 'C:\Program Files\Tailscale\tailscale.exe' funnel --bg --yes http://127.0.0.1:3000

# 현재 주소와 공개 여부 확인
& 'C:\Program Files\Tailscale\tailscale.exe' funnel status

# 이 웹 프록시만 외부 공개 중지 (기존 비공개 TCP 전달은 유지)
& 'C:\Program Files\Tailscale\tailscale.exe' funnel --https=443 off
```

`--bg` 설정은 Tailscale 서비스가 관리한다. 기기 이름을 다시 변경하면 새 주소로
Funnel 명령을 다시 실행하고 공유 주소를 갱신한다. 기존 Tailscale 내부 DB 전달은
여전히 `tailnet only`이며 인터넷에 공개하지 않았다. 기기 이름 변경에 따라
그 비공개 연결의 기기 DNS 이름도 `solar-believer.taild248cf.ts.net`으로 바뀐다.

검증: 공용 DNS가 반환한 Funnel 릴레이 IP로 HTTPS 인증서를 검증하며 접속해
`/health/ready`와 `/api/v1/summary`의 정상 응답을 확인했다. 공개 API와 로컬 API의
관측 행 수는 모두 4,199,043건으로 일치했다. 수집 중이므로 행 수는 바뀐다.
홈 화면도 HTTP 200을 반환했다.

참고: [Tailscale Funnel 공식 안내](https://tailscale.com/docs/features/tailscale-funnel).
아래 Cloudflare 주소와 `https.ps1`은 이전 방식의 접속 기록 및 보조 경로다.

## 이전 Cloudflare 임시 주소 기록

2026-12-03 KST 접속 주소: **https://dave-told-creativity-accepts.trycloudflare.com**

DB와 웹서버는 기존 Windows PC의 `C:/Users/jgm20/Solar_Believer`와 Docker에서 실행한다.
외부 컴퓨터는 위 HTTPS 주소를 브라우저에서 열면 된다. 별도의 프로젝트 설치나 DB 복사는 필요 없다.
Cloudflare Tunnel이 이 PC의 `solar-web-frontend`로 웹 요청을 전달하므로 로컬 주소와 같은 DB를 조회한다.
현재 주소는 로그인 없이 접속 가능하다.

## 접속 조건과 주소 수명

### 서버 IP로 직접 접속

웹 프록시는 기본적으로 `0.0.0.0:3000`에서 요청을 받는다. 같은 네트워크의
다른 PC에서 `http://<서버의 LAN IP>:3000`으로 접속한다. Windows 방화벽과
네트워크 정책에서 해당 포트의 접속을 허용해야 한다. 인터넷의 다른 네트워크에서는
위 HTTPS 터널 주소를 사용한다. LAN IP는 `Get-NetIPAddress -AddressFamily IPv4`로 확인한다.

`.env`의 `WEB_BIND_ADDRESS`와 `WEB_PORT`로 웹 주소와 포트를 바꿀 수 있다.
로컬 및 HTTPS 터널로만 접속하려면 `WEB_BIND_ADDRESS=127.0.0.1`로 설정한다.
변경 후 `docker compose up -d --no-deps --no-build web-frontend`를 실행한다.
API와 PostgreSQL의 호스트 포트는 계속 `127.0.0.1`에서만 수신한다.

### HTTPS 터널 접속

- 서버 PC의 전원·인터넷·Docker Desktop과 DB·웹·터널 컨테이너가 실행 중이어야 한다. 절전 중에는 접속할 수 없다.
- DB·웹·터널에는 `restart: unless-stopped`를 적용한다. 직접 중지한 컨테이너는 다시 시작해야 한다.
- 현재 주소는 Cloudflare Quick Tunnel의 임시 주소다. 터널 프로세스가 다시 시작되면 새 주소가 발급될 수 있다. README에 기록된 이전 주소가 계속 유효하다고 가정하지 않는다.
- 재시작 후 아래 Status 명령으로 새 주소를 확인하고 README와 이 문서의 접속 주소를 갱신한다.
- 고정 주소는 Cloudflare 계정과 연결할 도메인을 사용하는 정식 Tunnel 설정이 추가로 필요하다.
- GitHub는 코드와 접속 안내를 보관한다. 이 애플리케이션의 Python 서버나 운영 PostgreSQL DB를 실행하지 않는다.

## Windows 명령

프로젝트 루트의 PowerShell에서 실행한다. 기존 앱 컨테이너가 설치된 PC를 기준으로 한다.

```powershell
# 기존 DB·웹 컨테이너와 HTTPS 터널 시작, 현재 접속 주소 표시
.\scripts\https.ps1 -Action Start

# 현재 실행 중인 터널의 주소 확인
.\scripts\https.ps1 -Action Status

# 외부 접속만 중지; 로컬 DB와 웹은 유지
.\scripts\https.ps1 -Action Stop
```

별도 Compose 파일 `compose.https.yaml`은 기존 `solar-believer_default` 네트워크에 연결한다.
공유기 포트포워딩이나 DB 포트의 인터넷 공개는 사용하지 않는다.
터널 이미지는 검증에 사용한 digest로 고정한다.

초기 Docker 설치와 로컬 앱 실행은 [Docker 실행 안내](DOCKER.md)를 따른다.
터널의 주소 수명과 제한은 [Cloudflare Quick Tunnels 공식 문서](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)를 참고한다.

## 2026-12-03 검증 기록

- 외부 HTTPS의 홈·모델 화면 URL·`/health/ready`·`/api/v1/summary`와 화면 JS/CSS 4개가 HTTP 200을 반환했다.
- 외부 주소와 `localhost:3000`의 summary 응답이 일치했다. 검증 시 observations는 3,780,291행이었다. 수집에 따라 건수는 바뀐다.
- 현재 프런트 소스의 Docker `frontend-build` 단계 빌드 성공, Compose 설정 검증 및 `https.ps1 -Action Status`의 현재 주소 출력 성공.
- 전체 Python 테스트: 268 통과, 57 건너뜀, 6 실패. 실패는 dashboard/workspace의 야간 0 처리와 0이 아닌 값을 기대하는 집계 테스트이며, HTTPS 연결과 별개로 남아 있다. PostgreSQL 격리 테스트는 이 실행에서 활성화하지 않았다.

## 외부 접속 시 조회 시간 초과 수정 (2026-12-03)

DB 연결 확인은 통과해도 데이터 조회가 실패할 수 있다. 실제 점검에서는 DB에 연결된 상태에서
발전기·수집자료·모델 목록 요청이 지연되어 Nginx의 기존 30초 제한에 걸려 HTTP 504를 반환했다.
대용량 기상 테이블 전체 집계와 발전 이력의 중복 집계가 동시에 실행되는 경로를 확인했다.

- 발전기 목록에서 같은 발전 이력을 두 번 집계하던 코드를 한 번으로 줄였다.
- 발전 이력과 기상 집계에 필요한 열을 포함하는 인덱스를 기존 DB에 온라인으로 추가했다.
  일반 `VACUUM (ANALYZE)`로 visibility map을 갱신하여 index-only 조회가 가능하게 한다. 원본 행은 보존한다.
- 발전기 목록과 수집자료 요약만 웹 프록시에서 최대 60초 캐시하고, 동시 최초 조회는 하나로 합친다.
  응답의 `as_of`는 실제 집계 시각이며 `X-Solar-Cache` 헤더로 HIT/MISS를 확인할 수 있다.
  모델 수정·예측 실행·결과 조회는 이 캐시의 대상이 아니다.
- 브라우저 API 제한을 45초, 프록시 제한을 60초로 조정했다. 모든 API 호출에서 외부 취소와 시간 제한을 함께 처리하며,
  일부 브라우저에 없는 `AbortSignal.any` / `AbortSignal.timeout`에 의존하지 않는다.
- 모델 목록의 주기적 요청이 겹치지 않게 하고, 재조회에 성공하면 이전 오류 표시를 지운다.
- `https.ps1`은 주소가 로그에 있다는 사실만 확인하지 않고 외부 HTTPS의 `/health/ready`로 API·DB 준비 상태를 확인한다.

기존 DB를 새 PC에 복원한 뒤 조회 인덱스와 visibility map을 준비하려면 프로젝트 루트에서 실행한다.
운영 DB 접속 정보는 기존 `.env`를 사용하며, 대용량 테이블의 첫 실행에는 시간이 걸릴 수 있다.

```powershell
.\.venv\Scripts\python.exe -u -m scripts.optimize_web_queries
```

수정 관련 Python 테스트 27개와 브라우저 요청 처리 Node 테스트 6개 통과.
기존 야간 집계 실패 테스트는 이번 수정 범위에서 제외했으며 PostgreSQL 격리 테스트 24개는 활성화하지 않아 건너뛰었다.

운영 반영 후 외부 HTTPS에서 동시에 보낸 데이터 조회 8건 모두 HTTP 200을 반환했다.
캐시가 없는 새 조회 기준 발전기 137개 약 3초, 모델 54개 약 2초, 예측 선택지 약 2초,
수집자료 요약 약 10.4초였으며 같은 요청의 중복 집계가 캐시 잠금으로 합쳐졌다.
발전량 지도·SMP 목록도 정상 응답했고, 외부에서 받은 JS/CSS 4개의 해시가 로컬과 일치했다.
PostgreSQL 실행 계획에서 두 인덱스의 index-only scan을 확인했으며, 기상 집계 단독 실행은 약 3.5초였다.
이 수치는 점검 당시 측정값이며 장치 부하·수집량·네트워크에 따라 바뀐다.
