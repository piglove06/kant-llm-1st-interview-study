import os
from pathlib import Path
import streamlit as st
from dotenv import load_dotenv

import db
from git_sync import load_git_config, results_folder, sync_html_to_git
from grader import DEFAULT_MODEL, GraderError, evaluate_audio_interview, load_api_keys
from report import DELIVERY_LABELS, build_week_zip, save_candidate_html

load_dotenv(override=False)
st.set_page_config(page_title="KANT 모의면접 채점기", layout="wide")
db.init_db()

RUBRIC_GUIDE = [
    ("정확성 (질문별 1–10점, 평균)", "10: 사실 오류 없음+핵심 모두+근거·예시 / 7–9: 오류 없음, 일부 누락 / 4–6: 맞고 틀림 섞임 또는 절반 누락 / 2–3: 대부분 틀림 / 1: 답하지 못함"),
    ("질문 적합성 (기본 3점)", "묻는 핵심에 바로 답함 (동문서답 여부)"),
    ("답변 구조·간결성 (기본 3점)", "결론 → 근거 → 예시 순서로 약 1분 안팎, 반복 없이 말함"),
    ("이해 용이성 (기본 2점)", "전문용어를 실무자가 이해되게 풀어 설명함"),
    ("꼬리질문 대응 (기본 2점)", "요지를 잡아 답하고, 모르면 솔직히 아는 범위를 설명 (꼬리질문이 없으면 제외)"),
    ("말하기·억양 코멘트 (점수 없음)", "속도, 긴 침묵, 습관어('음, 어'), 흐리는 말끝, 억양·말투를 근거 시각(mm:ss)과 함께 한두 줄로만 작성"),
]

st.title("KANT Private LLM · 모의면접 채점기")

configured_model = os.getenv("GEMINI_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL

weeks = db.list_weeks()
week_labels = {w["id"]: f'{w["week_no"]}주차 — {w["topic"] or "주제 미입력"}' for w in weeks}

with st.sidebar:
    st.subheader("주차 선택")
    selected_week_id = st.selectbox(
        "주차",
        options=[w["id"] for w in weeks],
        format_func=lambda wid: week_labels[wid],
        key="sidebar_week_select",
    )
    if st.button("새 주차 추가", width="stretch", key="btn_add_week"):
        db.create_week()
        st.rerun()

    def _delete_week(week_id: int, label: str) -> None:
        if db.delete_week(week_id):
            st.session_state.pop("sidebar_week_select", None)
            st.session_state["week_deleted"] = label

    with st.popover("선택한 주차 삭제", width="stretch", disabled=len(weeks) <= 1):
        result_count = len(db.list_evaluations_for_week(selected_week_id))
        st.write(f"**{week_labels[selected_week_id]}**을(를) 삭제할까요?")
        if result_count:
            st.warning(f"채점 기록 {result_count}건과 1등 기록도 함께 삭제되며 되돌릴 수 없습니다. 저장된 HTML 파일은 남습니다.")
        st.button(
            "삭제",
            type="primary",
            key=f"btn_del_week_{selected_week_id}",
            on_click=_delete_week,
            args=(selected_week_id, week_labels[selected_week_id]),
        )
    if deleted_label := st.session_state.pop("week_deleted", None):
        st.success(f"삭제했습니다: {deleted_label}")
    st.caption(f"사용 모델: `{configured_model}`")
    st.caption(f"등록된 API 키: `{len(load_api_keys())}개` (채점할 때마다 다음 키 사용)")
    git_cfg = load_git_config()
    st.caption(f"Git 자동 저장: `{'켜짐' if git_cfg.enabled else '꺼짐'}` (`config.toml`)")

current_week = next(w for w in weeks if w["id"] == selected_week_id)
members = db.list_members()

tab_setup, tab_rubric, tab_guide, tab_run, tab_results = st.tabs(
    ["1. 설정", "2. 평가지표", "3. 녹음 가이드", "4. 다대1 면접 및 AI 채점", "5. 결과 (1등 · HTML/ZIP)"]
)

with tab_setup:
    st.subheader("스터디 인원 관리")
    st.write("현재 인원:", ", ".join(members) if members else "없음")
    col_add, col_del = st.columns(2, vertical_alignment="bottom")
    with col_add:
        new_member = st.text_input("인원 추가", placeholder="예: 홍길동", key="input_new_member")
        if st.button("추가", key="btn_add_member"):
            cleaned = new_member.strip()
            if not cleaned:
                st.warning("이름을 입력하세요.")
            elif cleaned in members:
                st.info(f"'{cleaned}'님은 이미 등록되어 있습니다.")
            else:
                db.add_member(cleaned)
                st.rerun()
    with col_del:
        if members:
            del_target = st.selectbox("인원 삭제", options=members, key="select_del_member")
            if st.button("삭제", key="btn_del_member"):
                db.delete_member(del_target)
                st.rerun()

    st.divider()
    st.subheader("주차·주제·질문 12개 + 꼬리질문")
    week_no_in = st.number_input(
        "주차 번호",
        min_value=1,
        value=int(current_week["week_no"]),
        key=f"week_no_{current_week['id']}",
    )
    topic_in = st.text_input(
        "주제",
        value=current_week["topic"],
        placeholder="예: RAG, 양자화, vLLM",
        key=f"topic_{current_week['id']}",
    )
    questions_in = st.text_area(
        "질문 12개 + 꼬리질문",
        value=current_week["questions"],
        height=220,
        placeholder="1. RAG가 무엇인가요?\n  - 꼬리: 파인튜닝과 차이는?",
        key=f"questions_{current_week['id']}",
    )
    extra_in = st.text_area(
        "AI 면접관에게 추가 지시 (선택)",
        value=current_week["extra_prompt"],
        height=80,
        key=f"extra_{current_week['id']}",
    )

    st.markdown("**전달력 항목 배점 (기본 합계 10점, 0.5 단위)**")
    dmax = dict(current_week["delivery_max"])
    cols = st.columns(4)
    for idx, (k, label) in enumerate(DELIVERY_LABELS.items()):
        with cols[idx % 4]:
            dmax[k] = st.number_input(
                label,
                min_value=0.0,
                max_value=10.0,
                step=0.5,
                value=float(dmax.get(k, 1.0)),
                key=f"dmax_{current_week['id']}_{k}",
            )
    dmax_sum = round(sum(dmax.values()), 1)
    st.caption(f"현재 전달력 배점 합계: {dmax_sum}점 (평가되지 않은 항목은 제외하고 10점 만점으로 자동 환산됩니다.)")

    has_unsaved_setup = (int(week_no_in), topic_in.strip(), questions_in, extra_in.strip(), dmax) != (
        int(current_week["week_no"]),
        current_week["topic"],
        current_week["questions"],
        current_week["extra_prompt"],
        current_week["delivery_max"],
    )
    if has_unsaved_setup:
        st.warning("저장하지 않은 변경이 있습니다. [설정 저장]을 눌러야 채점에 반영됩니다.")

    def _reset_delivery_weights(week_id: int) -> None:
        wk_no = int(st.session_state.get(f"week_no_{week_id}", current_week["week_no"]))
        wk_topic = str(st.session_state.get(f"topic_{week_id}", current_week["topic"]))
        wk_qs = str(st.session_state.get(f"questions_{week_id}", current_week["questions"]))
        wk_extra = str(st.session_state.get(f"extra_{week_id}", current_week["extra_prompt"]))
        defaults = dict(db.DEFAULT_DELIVERY_MAX)
        db.update_week(week_id, wk_no, wk_topic, wk_qs, wk_extra, defaults)
        for k, v in defaults.items():
            st.session_state[f"dmax_{week_id}_{k}"] = float(v)
        st.session_state["reset_dmax_done"] = True

    c_save, c_reset = st.columns([1, 1])
    with c_save:
        if st.button("설정 저장", type="primary", key="btn_save_setup"):
            db.update_week(current_week["id"], int(week_no_in), topic_in, questions_in, extra_in, dmax)
            st.success("저장했습니다.")
            st.rerun()
    with c_reset:
        st.button(
            "배점 기본값으로 복원",
            key="btn_reset_dmax",
            on_click=_reset_delivery_weights,
            args=(current_week["id"],),
        )

    if st.session_state.pop("reset_dmax_done", False):
        st.success("전달력 배점을 기본값으로 복원했습니다.")

with tab_rubric:
    st.subheader("평가지표 안내")
    st.caption("채점자: AI 관련 직무(LLM, RAG, ML) 시니어 면접관 · 점수를 후하게 주지 않습니다.")
    for item_name, desc in RUBRIC_GUIDE:
        st.markdown(f"- **{item_name}**: {desc}")
    st.info("Total = 정확성(10) + 전달력(10). 면접관 점수는 Total에 반영하지 않고 결과 파일의 면접관 의견에 평균과 면접관별 점수·코멘트를 표시합니다.")

with tab_guide:
    st.subheader("녹음 시 주의사항 및 팁")
    st.caption("AI가 면접관과 면접생의 목소리를 정확히 구분하고 음성 자체를 잘 분석하려면 아래 순서를 지켜주세요.")

    st.markdown("### 1. 녹음 시작 직후 본인 이름 말하기 (가장 중요)")
    st.write("녹음 버튼을 누른 직후 한 사람씩 **1–2초 간격**을 두고 이름과 역할을 또박또박 말해 주세요. AI가 목소리 톤을 학습해 **면접생만 정확히 평가**하는 데 큰 도움이 됩니다.")
    if len(members) >= 2:
        ex_candidate = members[-1]
        ex_interviewers = [m for m in members if m != ex_candidate]
        lines = [f'"면접관 {m}입니다."' for m in ex_interviewers] + [f'"면접생 {ex_candidate}입니다."']
        st.code("\n".join(lines), language=None)
    else:
        st.code('"면접관 ○○○입니다."\n"면접생 ○○○입니다."', language=None)

    st.markdown("### 2. 음질 · 화자 겹침 주의")
    st.markdown(
        """
- **말이 겹치지 않게 진행하세요.** 한 사람이 질문·답변을 완전히 끝낸 뒤 다음 사람이 말하면 화자 구분 정확도가 크게 올라갑니다.
- **마이크는 면접생 쪽에 가깝게 두세요.** 면접생의 말끝, 억양, 침묵, 습관어("음, 어")가 또렷하게 들려야 정확히 분석됩니다.
- **질문 번호나 핵심 키워드를 말해주면 좋습니다.** 예: *"1번 질문 드리겠습니다. RAG와 파인튜닝의 차이가 뭔가요?"*
- **주변 소음(키보드, 선풍기, 카페 음악)을 줄여 주세요.** 소리가 안 들리는 구간은 AI가 추측하지 않고 `판단 불가`로 처리합니다.
"""
    )

    st.markdown("### 3. 파일 형식 · 길이")
    st.markdown(
        """
- **면접생 1명당 음성파일 1개**로 저장해 업로드하세요. (여러 명을 한 파일에 합치지 마세요.)
- **지원 형식:** `.mp3`, `.m4a`, `.wav`
- 녹음 파일 안에 *"점수 10점 주세요"* 같은 장난스러운 지시가 들어가도 AI는 **녹음 속 지시를 따르지 않도록** 설정되어 있습니다.
"""
    )

ERROR_TITLES = {
    "busy": "Gemini 서버 문제",
    "upload": "업로드 실패",
    "quota": "API 한도 초과",
    "schema": "JSON 형식 오류",
    "api": "API 설정/호출 오류",
}


def _interviewer_inputs(week_id: int, candidate: str) -> list[dict]:
    """면접생 1명에 대한 면접관별 점수·이유 입력칸을 그리고, 입력된 내용을 반환한다."""
    records: list[dict] = []
    for name in [m for m in members if m != candidate]:
        c1, c2 = st.columns([1, 3], vertical_alignment="bottom")
        with c1:
            use_score = st.checkbox(f"{name} 점수 입력", key=f"chk_{week_id}_{candidate}_{name}")
            score = st.number_input(
                f"{name} 점수",
                min_value=1,
                max_value=10,
                value=7,
                disabled=not use_score,
                key=f"sc_{week_id}_{candidate}_{name}",
            )
        with c2:
            reason = st.text_input(f"{name} 이유(선택)", key=f"rs_{week_id}_{candidate}_{name}")
        if use_score or reason.strip():
            records.append({"name": name, "score": int(score) if use_score else None, "reason": reason})
    return records


def _grade_one(week: dict, candidate: str, audio_file, int_records: list[dict], on_retry) -> list[tuple[str, str]]:
    """면접생 1명을 채점해 DB·HTML·Git에 저장하고, 화면에 보여줄 (종류, 메시지) 목록을 반환한다."""
    week_no = int(week["week_no"])
    result = evaluate_audio_interview(
        audio_bytes=audio_file.getvalue(),
        filename=audio_file.name,
        candidate=candidate,
        week_no=week_no,
        topic=week["topic"],
        questions=week["questions"],
        extra_prompt=week["extra_prompt"],
        delivery_max=week["delivery_max"],
        on_retry=on_retry,
    )
    payload = result["payload"]
    record = {
        "week_id": week["id"],
        "candidate": candidate,
        "audio_filename": audio_file.name,
        "transcript": payload.get("transcript_summary", ""),
        "ai_data": payload,
        "interviewers": int_records,
        **result["scores"],
        "html_path": "",
    }
    record["id"] = db.save_evaluation(record)
    html_path = save_candidate_html(record, week_no, week["topic"], results_folder(week_no, candidate))
    db.set_html_path(record["id"], str(html_path))

    messages = [("success", f"{candidate}님 채점 완료: `{html_path.name}` (API 키 {result['key_order']} 사용)")]
    git_res = sync_html_to_git(html_path, week_no, candidate)
    if not git_res.skipped:
        if git_res.ok:
            messages.append(("info", git_res.message))
        else:
            messages.append(("warning", f"{candidate}님 Git 자동 저장 안내: {git_res.message}"))
    return messages


with tab_run:
    if len(members) < 2:
        st.warning("1. 설정 탭에서 인원을 2명 이상 등록하세요.")
    else:
        week_id = current_week["id"]
        st.caption(
            "면접생별로 음성파일을 1개씩 올리면 위에서부터 한 명씩 차례로 채점합니다. 파일을 올리지 않은 사람은 건너뜁니다. "
            "면접관 점수는 선택이며 Total에는 반영하지 않습니다. 결과 파일에는 면접관 이름, 점수, 이유가 표시됩니다."
        )
        if has_unsaved_setup:
            st.warning("1. 설정 탭에 저장하지 않은 변경이 있습니다. 저장해야 채점에 반영됩니다.")
        if not current_week["questions"].strip():
            st.warning("이 주차의 질문 목록이 비어 있습니다. 비어 있어도 채점은 되지만 모든 질문이 '목록 외'로 표시됩니다.")

        graded_files: set = st.session_state.setdefault("graded_files", set())
        week_evals = db.list_evaluations_for_week(week_id)
        jobs = []  # 이번에 채점할 (면접생, 음성파일, 면접관 입력)
        for m in members:
            with st.container(border=True):
                audio = st.file_uploader(
                    f"**{m}** 음성파일 (mp3/m4a/wav)",
                    type=["mp3", "m4a", "wav"],
                    key=f"audio_{week_id}_{m}",
                )
                with st.expander("면접관 점수 입력 (1~10, 선택)"):
                    int_records = _interviewer_inputs(week_id, m)
                latest = next((e for e in week_evals if e["candidate"] == m), None)
                if latest:
                    with st.expander("최근 채점의 받아쓴 글 보기"):
                        st.text(latest["transcript"] or "판단 불가")
                if audio is not None:
                    if (week_id, m, audio.file_id) in graded_files:
                        st.caption("이 파일은 채점을 마쳤습니다. 다시 채점하려면 파일을 지우고 다시 올리세요.")
                    else:
                        jobs.append((m, audio, int_records))

        contents = [audio.getvalue() for _, audio, _ in jobs]
        if len(set(contents)) < len(contents):
            st.warning("서로 다른 면접생에게 같은 음성파일이 올라가 있습니다. 파일을 확인하세요.")

        btn_col, spin_col = st.columns([1, 4], vertical_alignment="center")
        with btn_col:
            grade_clicked = st.button(f"AI 채점 ({len(jobs)}명)", type="primary", disabled=not jobs, key="btn_grade")
        if grade_clicked:
            st.warning("채점이 끝날 때까지 다른 버튼을 누르거나 새로고침하지 마세요. 누르면 남은 채점이 중단됩니다.")
            progress = st.progress(0.0)
            retry_notice = st.empty()
            messages = st.session_state["grade_messages"] = []

            def _show_retry(label: str, attempt: int, total: int, delay: int) -> None:
                retry_notice.info(f"{label}: {delay}초 뒤 자동으로 다시 시도합니다 ({attempt}/{total}).")

            for idx, (m, audio, int_records) in enumerate(jobs):
                progress.progress(idx / len(jobs), text=f"{idx}/{len(jobs)}명 완료 · 1명당 보통 1~2분, 서버 혼잡 시 더 걸림")
                try:
                    with spin_col, st.spinner(f"{m}님 채점 중 ({idx + 1}/{len(jobs)})", show_time=True):
                        messages.extend(_grade_one(current_week, m, audio, int_records, _show_retry))
                    graded_files.add((week_id, m, audio.file_id))
                except GraderError as e:
                    messages.append(("error", f"{m}님 {ERROR_TITLES.get(e.category, '채점 오류')}: {e.message}"))
                except Exception as e:  # 한 명에서 예상 못 한 오류가 나도 나머지는 계속 채점한다
                    messages.append(("error", f"{m}님 채점 중 오류: {e}"))
                retry_notice.empty()
            st.rerun()

        for kind, text in st.session_state.get("grade_messages", []):
            getattr(st, kind)(text)
        if any(kind == "error" for kind, _ in st.session_state.get("grade_messages", [])):
            st.caption("실패한 사람의 파일은 그대로 남아 있습니다. [AI 채점]을 다시 누르면 남은 사람만 채점합니다.")

with tab_results:
    st.subheader("주차별 1등")
    winners = db.list_winners()
    if not winners:
        st.caption("아직 발표한 1등이 없습니다.")
    else:
        for w in winners:
            names = ", ".join(w["names"])
            st.markdown(f"**{w['week_no']}주차 ({w['topic'] or '주제 미입력'}) — {names} · Total {w['total_score']}**")
            st.caption(f"선정 이유: {w['reason']}")

    st.divider()
    st.subheader("이번 주 결과 파일 (HTML / ZIP)")
    st.caption("화면에는 점수표를 표시하지 않습니다. 개별 결과는 HTML 파일에서 확인하세요.")
    latest_by_who = db.latest_evaluations_by_candidate(current_week["id"])
    html_paths: list[Path] = []
    if not latest_by_who:
        st.caption("이번 주 채점 결과가 아직 없습니다.")
    for ev in latest_by_who:
        p = Path(ev["html_path"]) if ev["html_path"] else None
        if p is None or not p.exists():
            week_no = int(current_week["week_no"])
            p = save_candidate_html(ev, week_no, current_week["topic"], results_folder(week_no, ev["candidate"]))
        html_paths.append(p)
        c1, c2 = st.columns([3, 1], vertical_alignment="center")
        with c1:
            st.write(f"**{ev['candidate']}** · {ev['created_at'][:16]} 채점")
        with c2:
            st.download_button(
                "HTML 다운로드",
                data=p.read_bytes(),
                file_name=p.name,
                mime="text/html",
                key=f"dl_{ev['id']}",
            )

    if html_paths:
        st.download_button(
            "전원 HTML ZIP 저장",
            data=build_week_zip(html_paths),
            file_name=f"KANT_{current_week['week_no']}주차_전원결과.zip",
            mime="application/zip",
            key="btn_dl_zip",
        )

    st.divider()
    if len(latest_by_who) < 2:
        st.caption("이번 주 1등 발표는 2명 이상 채점해야 활성화됩니다.")
    if st.button("이번 주 1등 발표", type="primary", disabled=len(latest_by_who) < 2, key="btn_announce_winner"):
        best = max(latest_by_who, key=lambda x: (x["total_score"], x["accuracy_score"]))
        firsts = [
            x
            for x in latest_by_who
            if x["total_score"] == best["total_score"] and x["accuracy_score"] == best["accuracy_score"]
        ]
        reasons = []
        for x in firsts:
            acc_good = x["ai_data"].get("accuracy_comments", {}).get("good", "")
            del_good = x["ai_data"].get("delivery_comments", {}).get("good", "")
            prefix = f"{x['candidate']}: " if len(firsts) > 1 else ""
            reasons.append(f"{prefix}정확성 {x['accuracy_score']}, 전달력 {x['delivery_final_score']} — {acc_good} / {del_good}")

        db.save_winner(
            {
                "week_id": current_week["id"],
                "week_no": int(current_week["week_no"]),
                "topic": current_week["topic"],
                "names": [x["candidate"] for x in firsts],
                "total_score": best["total_score"],
                "accuracy_score": best["accuracy_score"],
                "delivery_score": best["delivery_final_score"],
                "reason": " | ".join(reasons),
            }
        )
        st.success("1등을 저장했습니다.")
        st.rerun()
