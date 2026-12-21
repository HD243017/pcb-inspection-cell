# source env.sh : ROS2 Humble + 메시지 패키지(pcb_interfaces) + venv + 도메인 44, 프로젝트 폴더로 이동
_D="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source /opt/ros/humble/setup.bash
if [ -f "$_D/cell_link/ros2_ws/install/setup.bash" ]; then
  source "$_D/cell_link/ros2_ws/install/setup.bash"
else
  echo "[env] pcb_interfaces 가 빌드되지 않음: (cd cell_link/ros2_ws && colcon build)" >&2
fi
source "$_D/venv/bin/activate"
export ROS_DOMAIN_ID=${ROS_DOMAIN_ID:-44}
cd "$_D"
