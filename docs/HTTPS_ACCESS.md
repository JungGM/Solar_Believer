# 다른 컴퓨터에서 HTTPS로 접속하기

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
