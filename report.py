import html
import io
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

DELIVERY_LABELS = {
    "fit": "질문 적합성",
    "structure_conciseness": "답변 구조·간결성",
    "clarity": "이해 용이성",
    "followup": "꼬리질문 대응",
}


def _esc(text: Any) -> str:
    return html.escape(str(text if text is not None else ""))


def _interviewer_section(interviewers: list[dict[str, Any]]) -> str:
    """면접관 평균 점수와 면접관별 점수·코멘트를 HTML로 만든다. 입력이 없으면 빈 문자열."""
    if not interviewers:
        return ""
    scored = [h["score"] for h in interviewers if h.get("score") is not None]
    avg = f"{round(sum(scored) / len(scored), 1)} / 10" if scored else "점수 없음"
    rows = "".join(
        f"<li><b>{_esc(h.get('name'))}</b>: "
        f"{'점수 없음' if h.get('score') is None else str(h['score']) + '점'} — {_esc(h.get('reason') or '코멘트 없음')}</li>"
        for h in interviewers
    )
    return f"<h2>면접관 의견</h2><p>평균 점수: {avg} (Total에 반영하지 않음)</p><ul>{rows}</ul>"


def build_candidate_html(record: dict[str, Any], week_no: int, topic: str) -> str:
    """면접생 1명의 채점 결과로 HTML 보고서 문자열을 생성한다."""
    payload = record["ai_data"]
    acc_c = payload.get("accuracy_comments", {})
    del_c = payload.get("delivery_comments", {})
    questions = payload.get("questions", [])
    delivery_items = payload.get("delivery_items", [])
    date_str = str(record.get("created_at") or datetime.now().strftime("%Y-%m-%d"))[:10]

    q_rows = []
    for idx, q in enumerate(questions, start=1):
        tag = " (목록 외)" if q.get("asked_not_in_list") else ""
        c = q.get("comments", {})
        q_rows.append(
            f"""
            <div class="q-box">
              <h3>Q{idx}. {_esc(q.get("question"))}{tag} — {q.get("score")}점 <span class="ts">({_esc(q.get("timestamp"))})</span></h3>
              <ul>
                <li><b>장점</b>: {_esc(c.get("good"))}</li>
                <li><b>단점</b>: {_esc(c.get("bad"))}</li>
                <li><b>기타</b>: {_esc(c.get("etc"))}</li>
              </ul>
            </div>
            """
        )

    d_rows = []
    for item in delivery_items:
        key = item.get("key", "")
        pts = "제외" if item.get("points") is None else f'{item.get("points")}점'
        reason = item.get("reason") or "-"
        d_rows.append(
            f"<tr><td>{_esc(DELIVERY_LABELS.get(key, key))}</td><td>{pts}</td><td>{_esc(item.get('evidence_ts'))}</td><td>{_esc(reason)}</td></tr>"
        )

    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_esc(record["candidate"])} · {week_no}주차 모의면접 결과</title>
<style>
  body {{ font-family: system-ui, "Malgun Gothic", sans-serif; max-width: 820px; margin: 32px auto; padding: 0 16px; color: #17201c; }}
  h1 {{ font-size: 22px; margin-bottom: 6px; }}
  h2 {{ border-bottom: 2px solid #0f6b56; padding-bottom: 4px; margin-top: 28px; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 10px; }}
  th, td {{ border-bottom: 1px solid #d9ded9; padding: 8px; text-align: left; vertical-align: top; }}
  .ts {{ color: #66706b; font-size: 0.9em; }}
  .q-box {{ margin: 12px 0; padding: 10px 12px; border: 1px solid #e2e6e3; border-radius: 8px; }}
</style>
</head>
<body>
  <h1>{_esc(record["candidate"])} · {week_no}주차 {_esc(topic)}</h1>
  <p>{_esc(date_str)} · <b>Total {record["total_score"]} / 20</b> (정확성 {record["accuracy_score"]} + 전달력 {record["delivery_final_score"]})</p>

  <h2>정확성 ({record["accuracy_score"]} / 10)</h2>
  <ul>
    <li><b>장점</b>: {_esc(acc_c.get("good"))}</li>
    <li><b>단점</b>: {_esc(acc_c.get("bad"))}</li>
    <li><b>기타</b>: {_esc(acc_c.get("etc"))}</li>
  </ul>
  {"".join(q_rows)}

  <h2>전달력 ({record["delivery_final_score"]} / 10)</h2>
  <ul>
    <li><b>장점</b>: {_esc(del_c.get("good"))}</li>
    <li><b>단점</b>: {_esc(del_c.get("bad"))}</li>
    <li><b>기타</b>: {_esc(del_c.get("etc"))}</li>
  </ul>
  <p><b>말하기·억양 코멘트</b>: {_esc(payload.get("tone_comment"))}</p>
  <table>
    <tr><th>항목</th><th>점수</th><th>근거 시각</th><th>이유</th></tr>
    {"".join(d_rows)}
  </table>

  {_interviewer_section(record.get("interviewers", []))}
</body>
</html>
"""


def _next_html_name(week_no: int, candidate: str, folder: Path) -> str:
    """같은 이름의 파일이 폴더에 있으면 뒤 숫자를 1씩 올려 비어 있는 이름을 찾는다."""
    safe_name = "".join(c if c.isalnum() or c in ("_", "-") else "_" for c in candidate)
    number = 1
    while (folder / f"KANT_{week_no}주차_{safe_name}_{number}.html").exists():
        number += 1
    return f"KANT_{week_no}주차_{safe_name}_{number}.html"


def save_candidate_html(record: dict[str, Any], week_no: int, topic: str, folder: Path) -> Path:
    """면접생 1명의 HTML 파일을 folder(results/N주차/이름)에 저장한다.

    이미 저장한 적 있는 결과(html_path 있음)는 같은 이름으로 다시 만들고,
    새 결과는 폴더 안에서 겹치지 않는 번호를 붙인다.
    """
    folder.mkdir(parents=True, exist_ok=True)
    if record.get("html_path"):
        name = Path(record["html_path"]).name
    else:
        name = _next_html_name(week_no, record["candidate"], folder)
    path = folder / name
    path.write_text(build_candidate_html(record, week_no, topic), encoding="utf-8")
    return path


def build_week_zip(html_paths: list[Path]) -> bytes:
    """이번 주 인원별 HTML 파일들을 ZIP으로 묶어 내용을 반환한다(파일로 저장하지 않음)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in html_paths:
            if p.exists():
                zf.write(p, arcname=p.name)
    return buf.getvalue()
