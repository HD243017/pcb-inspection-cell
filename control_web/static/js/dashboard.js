/* =========================================================
   PCB 검사·이송 관제 대시보드 - 동작 (모든 탭 공통)
   - 대시보드 / 터틀봇 / 검사대 / 로봇암 페이지가 함께 사용합니다.
   - 페이지마다 있는 요소가 다르므로, 요소가 없으면 조용히 건너뜁니다.
   1) 시계            2) 카메라 스트림 / 검사 사진
   3) 주기적 데이터 갱신 (/api/dashboard)
   4) 버튼            5) 이력 필터
   6) rosbridge로 로봇 위치·경로 실시간 수신 (.env의 ROS_HOST가 있을 때만)
   7) rosbridge로 검사대 토픽 수신 (검사 셀 PC. .env의 INSPECT_ROS_HOST가 있을 때만)
   ========================================================= */

const REFRESH_MS = 2000;      // 대시보드 데이터 갱신 주기
const $ = (id) => document.getElementById(id);

// rosbridge 주소 (.env의 ROS_HOST로 app.py가 만듦). 있으면 지도 위 로봇·경로와 연결 배지는 6번(실제 토픽)이 맡고,
// 서버의 예시 데이터로 덮어쓰지 않음
const ROSBRIDGE_URL = document.body.dataset.rosbridge || '';
// 검사대 토픽을 받을 셀 PC rosbridge 주소 (.env의 INSPECT_ROS_HOST). 비면 검사대 탭은 예시 데이터
const INSPECT_ROSBRIDGE_URL = document.body.dataset.rosbridgeInspect || '';


/* ---------- 1. 시계 ---------- */
function pad(v) { return String(v).padStart(2, '0'); }

function updateClock() {
  const n = new Date();
  const time = `${pad(n.getHours())}:${pad(n.getMinutes())}:${pad(n.getSeconds())}`;
  setText('clock', `${n.getFullYear()}-${pad(n.getMonth() + 1)}-${pad(n.getDate())} ${time}`);
  setText('cam-time', time);
}
setInterval(updateClock, 1000);


/* ---------- 2. 카메라 / 검사 사진 (주소는 data-src) ---------- */
// 이미지가 들어오면 보여주고, 없거나 실패하면 '~ 자리' 안내를 보여줍니다.
function setupImage(img, fallback, fullBtn) {
  if (!img) return;
  img.addEventListener('load',  () => { fallback.style.display = 'none'; img.style.display = 'block'; });
  img.addEventListener('error', () => { fallback.style.display = 'flex'; img.style.display = 'none'; });
  if (img.dataset.src) img.src = img.dataset.src;

  fullBtn?.addEventListener('click', (e) => {
    e.preventDefault();
    img.closest('.cam-area').requestFullscreen?.();
  });
}
function showImage(img, fallback, src) {
  if (src) { img.src = src; return; }
  img.removeAttribute('src');
  img.style.display = 'none';
  fallback.style.display = 'flex';
}

// 터틀봇 카메라 (실시간 스트림)
setupImage($('cam-img'), $('cam-fallback'), $('cam-full'));

// 카메라 서버가 페이지보다 늦게 켜지거나 잠깐 끊겨도 다시 붙도록, 실패하면 3초 뒤 다시 시도
const camImg = $('cam-img');
camImg?.addEventListener('error', () => {
  const src = camImg.dataset.src;
  if (!src) return;
  setTimeout(() => { camImg.src = `${src}&t=${Date.now()}`; }, 3000);   // t: 브라우저 캐시를 피하려고 붙임
});

// 검사대 검사 사진: 셀 PC 이미지 서버에서 받아 옴 (토픽으로 사진을 받지 않음)
// - 새 결과가 오면 최신 사진을 보여 줌 (7번)
// - 검사 이력의 '사진 보기'를 누르면 그 검사 사진을 보여 주고, '최신으로'를 누를 때까지 그대로 둠
const VERDICT_PILL = { PASS: 'pill-blue', FAIL: 'pill-orange' };
const photoImg = $('photo-img');
setupImage(photoImg, $('photo-fallback'), $('photo-full'));
photoImg?.addEventListener('error', () => {
  if (photoImg.getAttribute('src')) setText('photo-fallback-sub', '사진을 불러오지 못했어요 (셀 PC 이미지 서버 확인)');
});

let photoPinned = false;   // true: 지난 검사 사진을 보는 중 (새 결과가 와도 안 바꿈)
let latestPhoto = null;    // 가장 최근 검사 사진 {id, time, verdict, src}

// 큰 사진 칸에 사진 한 장 표시 (p: {id, time, verdict, src})
function showPhoto(p) {
  if (!photoImg || !p) return;
  setText('photo-fallback-sub', '검사대에서 촬영한 사진이 여기에 표시돼요');
  showImage(photoImg, $('photo-fallback'), p.src);
  photoImg.alt = `${p.id} 검사 사진`;
  setText('photo-id', p.id);
  setText('photo-time', p.time);
  setText('photo-verdict', p.verdict);
  $('photo-verdict').className = `pill photo-verdict ${VERDICT_PILL[p.verdict] ?? 'pill-blue'}`;
  // 이력 표에서 지금 보는 행 표시
  document.querySelectorAll('#history tr').forEach((tr) => {
    tr.classList.toggle('row-selected', !!p.src && tr.querySelector('.history-photo')?.dataset.src === p.src);
  });
}
function setPhotoPinned(pinned) {
  photoPinned = pinned;
  if ($('photo-latest')) $('photo-latest').hidden = !pinned;
  setText('photo-mode', pinned ? '지난 검사 보는 중' : '최신 검사');
}

// 검사 이력의 '사진 보기' (행이 나중에 추가돼도 동작하게 표에 한 번만 걸어 둠)
$('history')?.addEventListener('click', (e) => {
  const btn = e.target.closest('.history-photo');
  if (!btn) return;
  const p = { ...btn.dataset };
  setPhotoPinned(!latestPhoto || p.src !== latestPhoto.src);
  showPhoto(p);
  $('photo-area')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
});
$('photo-latest')?.addEventListener('click', () => {
  setPhotoPinned(false);
  showPhoto(latestPhoto);
});


/* ---------- 3. 데이터 갱신 ---------- */
function setText(id, value) {
  const el = $(id);
  if (el && value !== undefined && el.textContent !== String(value)) el.textContent = value;
}
function setStyle(id, prop, value) {
  const el = $(id);
  if (el) el.style[prop] = value;
}

function render(d) {
  const s = d.summary;
  const r = d.robot;

  // ① 공정 현황
  setText('current-message', d.current_message);

  // ② 오늘 검사 수
  setText('k-total', s.total);

  // ③ 양품률 게이지 (원 둘레 339.3)
  setText('g-rate', s.pass_rate);
  setText('g-pass', s.pass);
  setText('g-fail', s.fail);
  $('gauge-arc')?.setAttribute('stroke-dasharray', `${(339.3 * s.pass_rate) / 100} 339.3`);

  // ⑤ 지도 위 로봇 (rosbridge를 쓰면 6번에서 실제 값으로 그림)
  if (!ROSBRIDGE_URL) {
    setStyle('robot', 'left', `${r.x_pct}%`);
    setStyle('robot', 'top', `${r.y_pct}%`);
    setText('pose', `x ${r.pose.x} · y ${r.pose.y} · θ ${r.pose.theta}°`);
    if (d.route) $('route')?.setAttribute('points', d.route);
  }

  // ⑧ 터틀봇 정보
  setText('r-state', r.state);
  if (!ROSBRIDGE_URL) {   // rosbridge를 쓰면 배터리·선속도는 6번에서 실제 값으로 씀
    drawBattery(r.battery);
    setText('r-speed', r.speed);
    setText('r-angular', r.angular_dps);
    setText('r-remain', r.remain_m);
  }
  setText('r-task', r.task);
  setText('r-dest', r.destination);
  setText('r-latency', r.latency_ms);

  // ④ 장비 상태 카드 (대시보드에만 있음. 경고가 생기거나 풀리면 2초 안에 반영)
  d.equipment?.forEach((e) => {
    const card = $(`equip-${e.key}`);
    if (!card) return;
    card.querySelector('.equip-detail').textContent = e.detail;
    const pill = card.querySelector('.equip-state');
    pill.textContent = e.state;
    pill.className = `pill pill-${e.color} equip-state`;
    card.querySelector('.equip-icon').className = `equip-icon ${e.color}`;
    card.classList.remove('equip-alert-high', 'equip-alert-warn');
    if (e.alert) card.classList.add(`equip-alert-${e.alert}`);
  });

  // 경고 (상단 바)
  if (d.alerts) renderAlerts(d.alerts);

  // 비상 정지 상태 (다른 사람이 정지·해제해도 2초 안에 반영)
  if (d.estop) setEstop(d.estop);

  // 연결 상태 (rosbridge를 쓰면 6번에서 실제 연결 상태로 표시)
  if (!ROSBRIDGE_URL) {
    $('conn')?.classList.toggle('off', !d.ros_connected);
    setText('conn-text', d.ros_connected ? 'rosbridge 연결됨' : '연결 끊김');
  }
}

async function refresh() {
  try {
    const res = await fetch('/api/dashboard');
    if (!res.ok) throw new Error(res.status);
    render(await res.json());
    if (ROSBRIDGE_URL) showRosConn();   // 서버가 다시 살아나면 rosbridge 연결 상태로 되돌림
  } catch (err) {
    $('conn')?.classList.add('off');
    setText('conn-text', '서버 연결 끊김');
  }
}
setInterval(refresh, REFRESH_MS);


/* ---------- 4. 버튼 (서버 API는 app.py에서 연결) ---------- */
// 명령을 보내고 서버 응답(JSON)을 돌려줍니다. 서버에 닿지 못하면 null.
async function sendCommand(cmd) {
  try {
    const res = await fetch(`/api/command/${cmd}`, { method: 'POST' });
    const data = await res.json();
    if (!data.ok && data.error) alert(data.error);   // 예: 비상 정지 중에는 다른 명령 불가
    return data;
  } catch (err) {
    console.error('명령 전송 실패:', cmd, err);
    return null;
  }
}
$('btn-pause-robot')?.addEventListener('click', () => sendCommand('pause_robot'));
$('btn-home')?.addEventListener('click', () => sendCommand('go_home'));

/* 비상 정지: 누르면 확인 없이 바로 정지. 정지 중에 누르면 해제 창(비밀번호)이 열림 */
const estopDialog = $('estop-dialog');

function setEstop(e) {
  const wasOn = document.body.classList.contains('estop-on');
  document.body.classList.toggle('estop-on', e.active);
  setText('estop-since', e.since ?? '');
  // 정지되는 순간 화면을 한 번 붉게 번쩍 (다른 사람이 눌러서 바뀐 경우도 포함)
  if (e.active && !wasOn) {
    document.body.classList.add('estop-flash');
    setTimeout(() => document.body.classList.remove('estop-flash'), 700);
  }
}

$('btn-estop')?.addEventListener('click', async () => {
  if (document.body.classList.contains('estop-on')) {
    $('estop-error').textContent = '';
    estopDialog.showModal();
    $('estop-password').focus();
    return;
  }
  const n = new Date();
  setEstop({ active: true, since: `${pad(n.getHours())}:${pad(n.getMinutes())}:${pad(n.getSeconds())}` });  // 화면은 바로 정지 표시
  const res = await sendCommand('estop');
  if (!res) alert('비상 정지 명령을 서버에 보내지 못했어요. 현장의 비상 정지 버튼을 바로 누르세요.');
  else setEstop(res.estop);
});

$('estop-cancel')?.addEventListener('click', () => {
  $('estop-password').value = '';
  estopDialog.close();
});

$('estop-form')?.addEventListener('submit', async (e) => {
  e.preventDefault();
  const input = $('estop-password');
  $('estop-submit').disabled = true;
  try {
    const res = await fetch('/api/estop/release', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ password: input.value }),
    });
    const data = await res.json();
    if (data.ok) {
      setEstop(data.estop);
      input.value = '';
      estopDialog.close();
    } else {
      $('estop-error').textContent = data.error;
      input.select();
    }
  } catch (err) {
    $('estop-error').textContent = '서버에 연결할 수 없어요.';
  } finally {
    $('estop-submit').disabled = false;
  }
});


/* ---------- 5. 이력 필터 (검사대 페이지: 전체 / PASS / FAIL) ---------- */
document.querySelectorAll('[data-filter]').forEach((btn) => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('[data-filter]').forEach((b) => b.classList.remove('selected'));
    btn.classList.add('selected');
    const f = btn.dataset.filter;
    document.querySelectorAll('#history tr').forEach((row) => {
      row.hidden = f !== 'all' && row.dataset.verdict !== f;
    });
  });
});


/* ---------- 4-1. 경고 (상단 바: 개수 버튼 + 누르면 목록) ----------
   경고는 서버(app.py build_alerts)가 조건으로 만들고, 조건이 풀리면 목록에서 빠짐 (사용자가 닫지 않음) */
function renderAlerts(alerts) {
  const btn = $('btn-alerts');
  if (!btn) return;
  const top = alerts[0]?.level ?? '';
  btn.classList.remove('alert-high', 'alert-warn');
  if (top) btn.classList.add(`alert-${top}`);
  setText('alert-count', alerts.length);
  setText('alert-panel-title', alerts.length ? `경고 ${alerts.length}건` : '경고 없음');

  const list = $('alert-list');
  list.replaceChildren();
  if (!alerts.length) {
    const li = document.createElement('li');
    li.className = 'alert-empty';
    li.textContent = '지금은 경고가 없어요.';
    list.append(li);
    return;
  }
  alerts.forEach((a) => {
    const li = document.createElement('li');
    li.className = `alert-item alert-${a.level}`;
    const level = document.createElement('span');
    level.className = 'alert-level';
    level.textContent = a.level === 'high' ? '위험' : '주의';
    const text = document.createElement('div');
    text.className = 'alert-text';
    const title = document.createElement('strong');
    title.textContent = a.title;
    const detail = document.createElement('span');
    detail.textContent = a.detail;
    const when = document.createElement('span');
    when.className = 'alert-time';
    when.textContent = `${a.since}부터 · ${a.minutes ? `${a.minutes}분째` : '방금'}`;
    text.append(title, detail, when);
    li.append(level, text);
    list.append(li);
  });
}

function setAlertPanel(open) {
  $('btn-alerts')?.setAttribute('aria-expanded', String(open));
  const panel = $('alert-panel');
  if (panel) panel.hidden = !open;
}
$('btn-alerts')?.addEventListener('click', (e) => {
  e.stopPropagation();
  setAlertPanel($('alert-panel').hidden);
});
// 목록 바깥을 누르거나 Esc를 누르면 닫힘
document.addEventListener('click', (e) => {
  if (!e.target.closest('.alerts')) setAlertPanel(false);
});
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') setAlertPanel(false);
});


/* ---------- 5-1. 운반 이력 펼치기 (터틀봇 페이지: 행을 누르면 실린 기판 목록) ---------- */
function toggleTrip(row) {
  const btn = row.querySelector('.trip-toggle');
  const detail = $(btn.getAttribute('aria-controls'));
  const open = btn.getAttribute('aria-expanded') !== 'true';
  btn.setAttribute('aria-expanded', String(open));
  detail.hidden = !open;
}
// 행 어디를 눌러도 펼쳐짐 (버튼은 키보드 사용자를 위해 둠)
document.querySelectorAll('.trip-row').forEach((row) => {
  row.addEventListener('click', () => toggleTrip(row));
});


/* ---------- 6. rosbridge로 로봇 위치·경로 직접 받기 (터틀봇 기본 토픽) ----------
   서버를 거치지 않고 브라우저가 바로 ROS 토픽을 구독합니다. (지도는 받자마자 그려야 끊김이 없음)
   - .env의 ROS_HOST가 비어 있으면 아무것도 하지 않고, 지도는 예시 데이터를 씁니다.
   - 받기만 하고 로봇에 명령은 보내지 않습니다.
   - 연결이 끊기면 3초마다 다시 연결하고, 지도에는 마지막으로 받은 위치를 그대로 둡니다. */

// 맵 정보: tools/map_to_png.py가 출력하는 값 (잘라낸 뒤의 origin, static/map.png 크기)
// 맵을 바꾸면 스크립트를 다시 실행해서 이 값과 style.css의 --map-ratio를 함께 바꿀 것
// (2026-12-18 터틀봇 담당 새 맵 maps/map1218_clean)
const MAP = { originX: -2.124, originY: -2.475, resolution: 0.05, widthPx: 112, heightPx: 97 };

// 맵 좌표(m) → 지도 위 % (이미지는 위쪽이 0이고 맵 좌표는 아래쪽이 0이라 세로를 뒤집음)
function mapToPercent(x, y) {
  const px = (x - MAP.originX) / MAP.resolution;
  const py = (y - MAP.originY) / MAP.resolution;
  return { left: (px / MAP.widthPx) * 100, top: 100 - (py / MAP.heightPx) * 100 };
}

// 쿼터니언(방향) → 바라보는 각도(도)
function yawDeg(q) {
  return Math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z)) * 180 / Math.PI;
}

// 지도 위에 로봇 그리기 (pose: geometry_msgs/Pose, map 기준)
function drawRobot(pose) {
  const p = pose.position;
  const yaw = yawDeg(pose.orientation);
  const pos = mapToPercent(p.x, p.y);
  setStyle('robot', 'left', `${pos.left}%`);
  setStyle('robot', 'top', `${pos.top}%`);
  setStyle('robot', 'visibility', '');
  // 화살표가 로봇이 바라보는 쪽을 가리키게 회전 (맵은 반시계가 +, 화면 회전은 시계가 + 라서 부호를 뒤집음)
  const arrow = document.querySelector('#robot .robot-dot svg');
  if (arrow) arrow.style.transform = `rotate(${-yaw}deg)`;
  setText('pose', `x ${p.x.toFixed(2)} · y ${p.y.toFixed(2)} · θ ${Math.round(yaw)}°`);
  robotXY = { x: p.x, y: p.y };
  drawRemain();
}

// 남은 거리: 로봇 위치에서 /plan 경로를 따라 목적지까지 실제로 갈 길의 길이 (직선거리 아님)
// 1) 경로 구간 중 로봇과 가장 가까운 구간을 찾고 2) 그 구간 위 가장 가까운 지점 → 구간 끝 → 나머지 구간 끝까지 더함
let planXY = [];     // /plan 점들 (map 좌표, m)
let robotXY = null;  // 로봇 위치 (map 좌표, m)
function drawRemain() {
  if (!robotXY || planXY.length < 2) { setText('r-remain', '-'); return; }
  let best = { d: Infinity, i: 0, t: 0 };
  for (let i = 0; i < planXY.length - 1; i++) {
    const a = planXY[i], b = planXY[i + 1];
    const dx = b.x - a.x, dy = b.y - a.y, len2 = dx * dx + dy * dy;
    const t = len2 ? Math.min(1, Math.max(0, ((robotXY.x - a.x) * dx + (robotXY.y - a.y) * dy) / len2)) : 0;
    const d = Math.hypot(robotXY.x - (a.x + t * dx), robotXY.y - (a.y + t * dy));
    if (d < best.d) best = { d, i, t };
  }
  const seg = (k) => Math.hypot(planXY[k + 1].x - planXY[k].x, planXY[k + 1].y - planXY[k].y);
  let remain = best.d + seg(best.i) * (1 - best.t);
  for (let k = best.i + 1; k < planXY.length - 1; k++) remain += seg(k);
  setText('r-remain', remain.toFixed(1));
}

let rosConnected = false;

// 배터리 % 표시 (글자 + 막대, 20% 미만이면 주황)
function drawBattery(pct) {
  setText('r-battery', `${pct}%`);
  setStyle('r-battery-bar', 'width', `${pct}%`);
  setStyle('r-battery-bar', 'background', pct < 20 ? 'var(--fail)' : '');
}

function showRosConn() {
  $('conn')?.classList.toggle('off', !rosConnected);
  setText('conn-text', rosConnected ? 'rosbridge 연결됨' : 'rosbridge 연결 끊김');
}

// nav_msgs/Path → SVG polyline points ("x%,y% x%,y% ..."). 점이 많으면 200개 정도로 줄임
function pathToPoints(msg) {
  const step = Math.max(1, Math.floor(msg.poses.length / 200));
  return msg.poses
    .filter((_, i) => i % step === 0 || i === msg.poses.length - 1)
    .map(({ pose }) => {
      const pos = mapToPercent(pose.position.x, pose.position.y);
      return `${pos.left.toFixed(2)},${pos.top.toFixed(2)}`;
    })
    .join(' ');
}

function connectRos() {
  if (!ROSBRIDGE_URL || !window.ROSLIB) return;
  const ros = new ROSLIB.Ros({ url: ROSBRIDGE_URL });

  ros.on('connection', () => { rosConnected = true; showRosConn(); });
  ros.on('error', () => {});   // 실패하면 바로 뒤에 close가 오므로 거기서 처리
  ros.on('close', () => {
    rosConnected = false;
    showRosConn();
    setTimeout(connectRos, 3000);
  });

  // 로봇 위치
  // - /robot_pose: 터틀봇 담당의 navigation_bridge가 map 기준으로 초당 10번 발행 → 부드럽게 움직임 (우선 사용)
  // - /amcl_pose: AMCL은 로봇이 약 25cm 움직일 때마다만 발행해서 점이 뚝뚝 튐 → /robot_pose가 없을 때만 사용
  let hasRobotPose = false;
  new ROSLIB.Topic({
    ros, name: '/robot_pose', messageType: 'geometry_msgs/msg/PoseStamped', throttle_rate: 100, queue_length: 1,
  }).subscribe((msg) => { hasRobotPose = true; drawRobot(msg.pose); });
  new ROSLIB.Topic({
    ros, name: '/amcl_pose', messageType: 'geometry_msgs/msg/PoseWithCovarianceStamped',
  }).subscribe((msg) => { if (!hasRobotPose) drawRobot(msg.pose.pose); });

  // 이동 경로 (/plan, navigation_bridge가 발행하는 전체 경로). 점이 많아서 0.5초에 한 번만 받음
  new ROSLIB.Topic({
    ros, name: '/plan', messageType: 'nav_msgs/msg/Path', throttle_rate: 500, queue_length: 1,
  }).subscribe((msg) => {
    $('route')?.setAttribute('points', pathToPoints(msg));
    planXY = msg.poses.map(({ pose }) => ({ x: pose.position.x, y: pose.position.y }));
    drawRemain();
  });

  // 로봇 앞 단기 경로 (/local_plan, 장애물을 피해 실제로 따라가는 짧은 궤적). 자주 바뀌므로 0.2초에 한 번
  new ROSLIB.Topic({
    ros, name: '/local_plan', messageType: 'nav_msgs/msg/Path', throttle_rate: 200, queue_length: 1,
  }).subscribe((msg) => $('route-local')?.setAttribute('points', pathToPoints(msg)));

  // 배터리 (/battery_state, 초당 20번 오므로 1초에 한 번만 받음)
  // percentage는 표준이 0~1이지만 터틀봇3는 0~100으로 보냄 → 1 이하면 100을 곱해서 둘 다 처리
  new ROSLIB.Topic({
    ros, name: '/battery_state', messageType: 'sensor_msgs/msg/BatteryState', throttle_rate: 1000, queue_length: 1,
  }).subscribe((msg) => {
    const p = msg.percentage <= 1 ? msg.percentage * 100 : msg.percentage;
    drawBattery(Math.round(Math.min(100, Math.max(0, p))));
  });

  // 선속도·각속도 (/odom의 twist). 0.2초에 한 번만 받음
  // 각속도는 rad/s로 오지만 보기 쉽게 °/s로 바꿔서 보여 줌
  new ROSLIB.Topic({
    ros, name: '/odom', messageType: 'nav_msgs/msg/Odometry', throttle_rate: 200, queue_length: 1,
  }).subscribe((msg) => {
    setText('r-speed', Math.abs(msg.twist.twist.linear.x).toFixed(2));
    setText('r-angular', Math.round(Math.abs(msg.twist.twist.angular.z) * 180 / Math.PI));
  });
}

if (ROSBRIDGE_URL) {
  // 실제 값이 오기 전까지 예시 위치·경로를 지움 (예시 값을 실제 위치로 착각하지 않게)
  $('route')?.setAttribute('points', '');
  $('route-local')?.setAttribute('points', '');
  setStyle('robot', 'visibility', 'hidden');
  setText('pose', '로봇 위치 기다리는 중');
  setText('r-battery', '-');   // 실제 배터리·속도가 오기 전까지 예시 값을 지움
  setStyle('r-battery-bar', 'width', '0%');
  setText('r-speed', '-');
  setText('r-angular', '-');
  setText('r-remain', '-');
  showRosConn();
  connectRos();
}


/* ---------- 7. rosbridge로 검사대 토픽 받기 (검사 셀 PC) ----------
   - 셀 PC가 띄운 rosbridge(.env의 INSPECT_ROS_HOST)에 터틀봇과 따로 연결합니다. 비어 있으면 아무것도 안 함.
   - 토픽·메시지: docs/관제_전달사항.md (셀 담당 회신 2026-12-17)
   - 받는 것: 현재 판정(/inspection/state), 판정 결과(/inspection/result)
   - 검사 사진은 토픽(/inspection/image)으로 받지 않고, 결과의 image_file(이미지 서버 기준 경로)로
     셀 PC 이미지 서버에서 필요한 사진만 받아 봅니다. (주소 앞부분은 .env의 INSPECT_ROS_HOST·INSPECT_IMAGE_PORT)
   - 셀은 ACK를 받을 때까지 같은 결과를 5초마다 다시 보냄 → 화면은 msg_id로 한 번만 반영.
     ACK는 브라우저가 아니라 DB에 저장하는 서버(ros_bridge.py)가 보내므로 여기서는 보내지 않습니다.
   - 양품률·오늘 검사 수·지난 검사 이력·마지막 판정은 서버가 DB 값으로 줍니다 (.env에 DB_USER가 없으면 예시 값).
     화면은 그 뒤에 들어온 결과를 검사 시각 순서 자리에 끼워 넣습니다 (재전송 때문에 도착 순서가 다를 수 있음).
   - 연결이 끊기면 3초마다 다시 연결합니다. */

// 셀 PC 이미지 서버 주소 (app.py가 만듦)
const INSPECT_IMAGE_BASE = document.body.dataset.inspectImageBase || '';

// 메시지 타입 (셀 PC의 pcb_interfaces 패키지). 이름이 바뀌면 여기만 고치면 됨
const INSPECT_TYPES = {
  state: 'pcb_interfaces/msg/InspectionState',
  result: 'pcb_interfaces/msg/InspectionResult',
};
// 상태·항목 결과 → [화면 글자, 뱃지 색]. inspect.html의 state_pill·check_pill과 같게 유지
const INSPECT_STATE = {
  IDLE: ['대기', 'pill-gray'], INSPECTING: ['검사 중', 'pill-blue'], DONE: ['판정 완료', 'pill-green'],
  RETEST: ['재검사', 'pill-orange'], ERROR: ['오류', 'pill-danger'],
};
const CHECK_RESULT = { PENDING: ['대기', 'pill-gray'], OK: ['OK', 'pill-green'], NG: ['NG', 'pill-orange'] };
// 재검사·오류 이유 (detail). 모르는 값은 그대로 보여 줌
const INSPECT_DETAIL = { no_id: '기판 라벨을 읽지 못했어요', camera: '카메라 이상' };
// 최근 판정 칸 최대 개수 (app.py의 STRIP_LIMIT → inspect.html의 data-max. 한 곳에서만 정함)
const STRIP_MAX = Number($('verdict-strip')?.dataset.max) || 20;
const HISTORY_MAX = 50;    // 검사 이력 표에 화면이 직접 붙이는 최대 줄 수

let inspectConnected = false;
const seenResults = new Set();   // 이미 반영한 결과의 msg_id (재전송된 결과를 거르려고)

// ROS 시각(header.stamp) → "HH:MM:SS"
function stampToTime(st) {
  const n = st?.sec ? new Date(st.sec * 1000) : new Date();
  return `${pad(n.getHours())}:${pad(n.getMinutes())}:${pad(n.getSeconds())}`;
}
function pillSpan(text, cls) {
  const el = document.createElement('span');
  el.className = `pill ${cls}`;
  el.textContent = text;
  return el;
}
// image_file → 사진 주소. 전체 주소(http...)면 그대로, 경로면 이미지 서버 주소 뒤에 붙임
function inspectImageUrl(file) {
  if (!file) return '';
  if (/^https?:\/\//.test(file)) return file;
  if (!INSPECT_IMAGE_BASE) return '';
  return INSPECT_IMAGE_BASE + (file.startsWith('/') ? '' : '/') + file.split('/').map(encodeURIComponent).join('/');
}

// ROS 시각(header.stamp) → 초 (정렬용). 없으면 지금 시각
function stampToSec(st) {
  return st?.sec ? st.sec + (st.nanosec ?? 0) / 1e9 : Date.now() / 1000;
}

// 현재 판정 카드 (/inspection/state)
// 셀은 검사가 끝나면 product_id가 빈 IDLE을 1초마다 보냄 → 그때는 마지막으로 끝난 검사의 판정을 보여 줌
let inspectStartMs = null;   // 경과 시간 기준 (검사 시작을 본 브라우저 시각. 셀 PC와 시계가 달라도 맞음)
let inspectKey = '';
let lastResult = null;       // 마지막으로 끝난 검사 {id, time, verdict, ts, checks}
let lastState = null;        // 마지막으로 받은 /inspection/state
function drawInspectState(msg) {
  lastState = msg;
  const showLast = msg.state === 'IDLE' && !msg.product_id && lastResult;
  if (showLast) {
    msg = { ...msg, product_id: lastResult.id, progress: 100, checks: lastResult.checks };
  }
  const last = $('i-last');
  if (last) {
    last.hidden = !showLast;
    last.textContent = showLast ? `마지막 판정 ${lastResult.verdict} · ${lastResult.time}` : '';
  }

  const [label, cls] = INSPECT_STATE[msg.state] ?? [msg.state, 'pill-gray'];
  setText('i-state', label);
  if ($('i-state')) $('i-state').className = `pill ${cls}`;
  setText('i-id', msg.product_id || '-');
  setText('i-progress', msg.progress);
  setStyle('i-progress-bar', 'width', `${msg.progress}%`);

  const detail = $('i-detail');
  if (detail) {
    const show = (msg.state === 'RETEST' || msg.state === 'ERROR') && msg.detail;
    detail.hidden = !show;
    detail.textContent = show ? (INSPECT_DETAIL[msg.detail] ?? msg.detail) : '';
  }

  // 새 기판 검사를 시작하면 경과 시간을 0부터
  const key = `${msg.product_id}|${msg.state === 'INSPECTING'}`;
  if (msg.state === 'INSPECTING' && key !== inspectKey) inspectStartMs = Date.now();
  if (msg.state !== 'INSPECTING') inspectStartMs = null;
  inspectKey = key;

  const list = $('i-checks');
  if (list) {
    list.replaceChildren(...(msg.checks ?? []).map((ck) => {
      const li = document.createElement('li');
      const name = document.createElement('span');
      name.textContent = ck.name;
      li.append(name, pillSpan(...(CHECK_RESULT[ck.result] ?? [ck.result, 'pill-gray'])));
      return li;
    }));
  }
}
setInterval(() => {
  if (inspectStartMs) setText('i-elapsed', Math.round((Date.now() - inspectStartMs) / 1000));
}, 1000);

// 검사 시각(ts) 순서에 맞는 자리에 끼워 넣음 (newestFirst: 표처럼 최신이 위, 아니면 최근 판정 칸처럼 최신이 오른쪽)
// 셀은 ACK를 못 받은 결과를 몰아서 다시 보내서, 도착 순서가 검사 순서와 다를 수 있음
function insertByTime(parent, el, ts, newestFirst) {
  const next = [...parent.children].find((c) => {
    const t = Number(c.dataset.ts);
    if (!c.dataset.ts) return newestFirst;   // 시각이 없는 줄(예시 데이터)보다는 앞에
    return newestFirst ? t < ts : t > ts;
  });
  parent.insertBefore(el, next ?? null);
}

// 검사 이력 표에 결과 한 줄 추가 (_history.html과 같은 모양, 검사 시각 순서 자리에)
function addHistoryRow(p) {
  const tbody = $('history');
  if (!tbody || !$('history-card')) return;   // 검사대 페이지에만
  const tr = document.createElement('tr');
  tr.dataset.verdict = p.verdict;
  tr.dataset.ts = p.ts;
  const td = (child, cls) => {
    const cell = document.createElement('td');
    if (cls) cell.className = cls;
    if (typeof child === 'string') cell.textContent = child; else cell.append(child);
    return cell;
  };
  const photoCell = document.createElement('td');
  if (p.src) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'btn btn-sm history-photo';
    Object.assign(btn.dataset, { id: p.id, time: p.time, verdict: p.verdict, src: p.src });
    btn.textContent = '사진 보기';
    photoCell.append(btn);
  } else {
    photoCell.append(Object.assign(document.createElement('span'), { className: 'muted', textContent: '-' }));
  }
  tr.append(
    td(p.time, 'time num'), td(p.id, 'id'),
    td(pillSpan(p.verdict, VERDICT_PILL[p.verdict] ?? 'pill-blue')),
    td('-'), td(pillSpan('검사 완료', 'pill-gray')), photoCell,
  );
  // 지금 고른 필터(전체/PASS/FAIL)에 맞게 숨김
  const f = document.querySelector('[data-filter].selected')?.dataset.filter ?? 'all';
  tr.hidden = f !== 'all' && p.verdict !== f;
  insertByTime(tbody, tr, p.ts, true);
  tr.classList.add('live-row');
  const live = tbody.querySelectorAll('tr.live-row');
  if (live.length > HISTORY_MAX) live[live.length - 1].remove();
}

// 판정 결과 (/inspection/result): msg_id로 한 번만 반영
function addInspectResult(msg) {
  const key = msg.msg_id || `${msg.product_id}|${msg.header?.stamp?.sec}`;
  if (seenResults.has(key)) return;   // 재전송된 결과 (ACK 전까지 5초마다 옴)
  seenResults.add(key);
  if (seenResults.size > 1000) seenResults.delete(seenResults.values().next().value);   // 너무 쌓이지 않게

  const p = {
    id: msg.product_id || '-', time: stampToTime(msg.header?.stamp), ts: stampToSec(msg.header?.stamp),
    verdict: msg.verdict, src: inspectImageUrl(msg.image_file),
  };
  addHistoryRow(p);

  // 검사 사진·현재 판정 카드: 이 결과가 지금까지 받은 것 중 가장 최근 검사일 때만 바꿈
  const newest = !latestPhoto || !(latestPhoto.ts > p.ts);
  if (newest) {
    latestPhoto = p;
    if (!photoPinned) showPhoto(p);
    lastResult = { ...p, checks: msg.checks ?? [] };
    if (lastState) drawInspectState(lastState);
  }

  // 최근 판정 칸 (왼쪽이 오래된 것, 마지막이 최신)
  const strip = $('verdict-strip');
  if (strip) {
    const li = document.createElement('li');
    li.className = `verdict-cell ${msg.verdict === 'PASS' ? 'pass' : 'fail'}`;
    li.title = `${msg.product_id} · ${msg.verdict} · ${p.time}`;
    li.dataset.ts = p.ts;
    const sr = document.createElement('span');
    sr.className = 'sr-only';
    sr.textContent = `${msg.product_id} ${msg.verdict}`;
    li.append(sr);
    insertByTime(strip, li, p.ts, false);
    while (strip.children.length > STRIP_MAX) strip.firstElementChild.remove();
    setText('rv-count', strip.children.length);
    setText('rv-fail', strip.querySelectorAll('.verdict-cell.fail').length);
  }
}

function subscribeInspect(ros) {
  new ROSLIB.Topic({ ros, name: '/inspection/state', messageType: INSPECT_TYPES.state, queue_length: 1 })
    .subscribe(drawInspectState);
  // 결과는 하나도 놓치면 안 되므로 throttle·queue 제한을 두지 않음
  new ROSLIB.Topic({ ros, name: '/inspection/result', messageType: INSPECT_TYPES.result })
    .subscribe(addInspectResult);
}

function connectInspectRos() {
  if (!window.ROSLIB) return;
  const ros = new ROSLIB.Ros({ url: INSPECT_ROSBRIDGE_URL });

  ros.on('connection', () => {
    inspectConnected = true;
    console.info('[검사대] rosbridge 연결됨:', INSPECT_ROSBRIDGE_URL);
  });
  ros.on('error', () => {});   // 실패하면 바로 뒤에 close가 오므로 거기서 처리
  ros.on('close', () => {
    if (inspectConnected) console.warn('[검사대] rosbridge 연결 끊김, 3초 뒤 다시 연결');
    inspectConnected = false;
    setTimeout(connectInspectRos, 3000);
  });

  subscribeInspect(ros);
}

// 서버가 DB에서 준 지난 검사(검사 이력 표의 data-msg-id 줄)를 이어받음
// → 같은 결과가 다시 와도 두 번 넣지 않고, 마지막 판정·최신 사진도 DB 값부터 시작
function loadInspectFromServer() {
  document.querySelectorAll('#history tr[data-msg-id]').forEach((tr) => seenResults.add(tr.dataset.msgId));
  const lastEl = $('i-last');
  if (lastEl?.dataset.last) {
    lastResult = JSON.parse(lastEl.dataset.last);
    latestPhoto = lastResult;
    return true;
  }
  return false;
}

if (INSPECT_ROSBRIDGE_URL && loadInspectFromServer()) {
  // DB에 지난 검사가 있으면 서버가 그린 화면(마지막 판정, 최근 판정, 사진)을 그대로 두고 연결만
  connectInspectRos();
} else if (INSPECT_ROSBRIDGE_URL) {
  // 실제 값이 오기 전까지 예시 값을 지움 (예시를 실제 검사로 착각하지 않게)
  setText('i-id', '-');
  setText('i-state', '연결 기다리는 중');
  if ($('i-state')) $('i-state').className = 'pill pill-gray';
  setText('i-progress', 0);
  setStyle('i-progress-bar', 'width', '0%');
  setText('i-elapsed', 0);
  if ($('i-detail')) $('i-detail').hidden = true;
  const empty = document.createElement('li');
  empty.className = 'check-empty';
  empty.textContent = '검사를 시작하면 항목이 표시돼요';
  $('i-checks')?.replaceChildren(empty);
  $('verdict-strip')?.replaceChildren();
  setText('rv-count', 0);
  setText('rv-fail', 0);
  if (photoImg) {
    showImage(photoImg, $('photo-fallback'), '');
    setText('photo-id', '-');
    setText('photo-time', '-');
    setText('photo-verdict', '대기');
    $('photo-verdict').className = 'pill photo-verdict pill-gray';
  }
  connectInspectRos();
}
