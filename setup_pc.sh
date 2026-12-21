#!/usr/bin/env bash
# 새 셀 PC(Ubuntu 22.04) 설치 한 번에: 시스템 패키지, ROS2 Humble + rosbridge + colcon, venv, 메시지 패키지 빌드.
# ROS2 저장소(packages.ros.org)는 이미 등록돼 있다고 가정한다(docs/HANDOFF_LINUX.md 3절).
#   bash setup_pc.sh        (sudo 비밀번호를 물어본다)
# 끝나면 dialout·video 권한 적용을 위해 로그아웃 -> 로그인.
# (예전 setup_linux.sh + setup_ros_link.sh 를 합친 것. 원본은 archive/)
set -e
cd "$(dirname "$0")"
NET=192.168.0.0/24

sudo apt update
# 기본 + 작업 도구
sudo apt install -y python3-venv python3-pip python3-tk fonts-nanum fonts-dejavu-core \
    v4l-utils unzip terminator git curl wget gpg apt-transport-https
# ROS2 Humble, rosbridge(관제 웹 연결), colcon(메시지 패키지 빌드)
sudo apt install -y ros-humble-ros-base ros-humble-rosbridge-suite python3-colcon-common-extensions

# Sublime Text (공식 저장소)
if ! command -v subl >/dev/null; then
    wget -qO - https://download.sublimetext.com/sublimehq-pub.gpg | gpg --dearmor | \
        sudo tee /etc/apt/trusted.gpg.d/sublimehq-archive.gpg >/dev/null
    echo "deb https://download.sublimetext.com/ apt/stable/" | \
        sudo tee /etc/apt/sources.list.d/sublime-text.list >/dev/null
    sudo apt update && sudo apt install -y sublime-text
fi

# 시리얼(아두이노)·카메라 권한
sudo usermod -aG dialout,video "$USER"

# 방화벽: 같은 공유기(192.168.0.0/24)에서 오는 것만 허용 (ROS2 DDS UDP 7400번대, rosbridge 9090, 사진 서버 8000)
#   ufw 가 꺼져 있으면 규칙만 저장된다. 켜는 것은 팀과 정한 뒤: sudo ufw enable
sudo ufw allow from "$NET" comment 'ROS2 DDS + rosbridge + photo (LAN)'

# 새 터미널마다 ROS2 + 팀 도메인 44
grep -q "/opt/ros/humble/setup.bash" ~/.bashrc || echo "source /opt/ros/humble/setup.bash" >> ~/.bashrc
grep -q "ROS_DOMAIN_ID" ~/.bashrc || echo "export ROS_DOMAIN_ID=44" >> ~/.bashrc

# 파이썬 venv (rclpy 를 쓰려고 --system-site-packages)
[ -d venv ] || python3 -m venv --system-site-packages venv
./venv/bin/pip install -r requirements.txt

# 메시지 패키지 pcb_interfaces
( source /opt/ros/humble/setup.bash && cd cell_link/ros2_ws && colcon build )

echo
echo "=== 설치 끝. 로그아웃 -> 로그인 한 뒤: bash start_cell.sh ==="
