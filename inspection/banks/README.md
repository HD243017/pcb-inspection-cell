# banks/ — 정상 보드 기준 묶음 (git 에 올리지 않음)

`bank_<조건>/` = 정상 보드 사진(정면으로 편 것) + `golden.png` + `index.csv` + `thresholds.json`.
카메라 높이·지그·조명이 바뀌면 다시 만든다. 만드는 법: `python inspection/vision/parts_inspect.py bank --light <조건>`
(조건의 정상 사진은 `data/desk_results.csv` 에서 찾는다). 지금 있는 것: `bank_jigcase`(2026-12-08, 윈도우 시절 8보드 84장).
