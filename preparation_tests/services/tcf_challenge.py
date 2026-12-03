"""Schedule, feedback and comparison for the 14-day TCF challenge."""
from datetime import timedelta

from .daily_tcf import EPOCH, LABELS, SKILLS, daily_session, grade_questions


LAST_DAY = 14
CHECKPOINT_TOPICS = {1: 2, LAST_DAY: 5}
PRACTICE_TOPICS = (0, 1, 3, 4, 6)


def recording_key(challenge, day, skill):
    return f"tcf-challenge-{challenge.recording_id}-{day}-{skill}"


def practice_material(day, skill, topic):
    session = daily_session(EPOCH + timedelta(days=topic * len(SKILLS) + SKILLS.index(skill)))
    session["key"] = f"{day}-{skill}-{topic}"
    return session


def mark(attempt):
    if attempt is None or not attempt.completed_at:
        return None
    if attempt.skill in ("ce", "co"):
        return attempt.state["correct"], attempt.state["total"]
    feedback = attempt.state.get("coaching", {})
    return (feedback["score"], 100) if feedback.get("score") is not None else None


def evidence(attempt):
    if attempt is None or not attempt.completed_at:
        return None
    state = attempt.state
    if attempt.skill in ("ce", "co"):
        return state.get("focus")
    return next(iter(state.get("coaching", {}).get("coaching", {}).get("priorities", [])), None)


def available_day(challenge, today):
    return min(LAST_DAY, (today - challenge.started_on).days + 1)


def select_sessions(day, attempts):
    existing = [attempt for attempt in attempts if attempt.day == day]
    if day in CHECKPOINT_TOPICS:
        return [(skill, CHECKPOINT_TOPICS[day]) for skill in SKILLS]
    if existing:
        return [(existing[0].skill, existing[0].topic_index)]

    block_start = 2 + ((day - 2) // len(SKILLS)) * len(SKILLS)
    used = {attempt.skill for attempt in attempts if block_start <= attempt.day < day}
    recent = {}
    for attempt in attempts:
        if attempt.day < day and mark(attempt) is not None:
            recent[attempt.skill] = mark(attempt)
    remaining = [skill for skill in SKILLS if skill not in used] or SKILLS
    skill = min(remaining, key=lambda code: recent[code][0] / recent[code][1] if code in recent else 2)
    previous_topics = {attempt.topic_index for attempt in attempts if attempt.skill == skill and attempt.day < day}
    topic = next((topic for topic in PRACTICE_TOPICS if topic not in previous_topics), PRACTICE_TOPICS[0])
    return [(skill, topic)]


def latest_focus(skill, day, attempts):
    return next((focus for attempt in reversed(attempts)
                 if attempt.skill == skill and attempt.day < day and (focus := evidence(attempt))), None)


def question_feedback(session, answers):
    result = grade_questions(session, answers)
    wrong = next((row for row in result["rows"] if not row["is_correct"]), None)
    focus = None
    if wrong:
        action = ("Note la proposition de départ, puis attends la confirmation finale."
                  if session["skill"] == "co" else
                  "Repère les mots du document qui justifient ta réponse, puis vérifie les exceptions.")
        focus = {"diagnosis": wrong["prompt"], "evidence": wrong["evidence"], "action": action,
                 "drill": "Sur le nouveau sujet, justifie ton choix avec un indice précis."}
    return result, focus


def comparison(challenge, attempts):
    by_session = {(attempt.day, attempt.skill): attempt for attempt in attempts}
    rows = []
    for skill in SKILLS:
        before = by_session.get((1, skill))
        after = by_session.get((LAST_DAY, skill))
        first_mark, final_mark = mark(before), mark(after)
        first_rubric = before.state.get("coaching", {}).get("coaching", {}).get("version") if before else None
        final_rubric = after.state.get("coaching", {}).get("coaching", {}).get("version") if after else None
        comparable = skill in ("ce", "co") or (first_rubric and first_rubric == final_rubric)
        difference = None
        overtime = bool((before and before.state.get("overtime")) or (after and after.state.get("overtime")))
        if first_mark and final_mark and comparable and not overtime and first_mark[1] == final_mark[1]:
            difference = final_mark[0] - first_mark[0]
        rows.append({
            "skill": skill, "label": LABELS[skill], "before": first_mark, "after": final_mark,
            "difference": difference, "overtime": overtime,
            "perfect_final": skill in ("ce", "co") and final_mark is not None and final_mark[0] == final_mark[1],
            "first_focus": evidence(before), "final_focus": evidence(after),
            "before_recording": recording_key(challenge, 1, skill) if skill == "eo" and before and before.completed_at else "",
            "after_recording": recording_key(challenge, LAST_DAY, skill) if skill == "eo" and after and after.completed_at else "",
        })
    return rows


def final_revision_plan(attempts):
    """Prioritize missing feedback, time management and concrete errors."""
    priorities = []
    for attempt in attempts:
        if attempt.day != LAST_DAY or not attempt.completed_at:
            continue
        skill = attempt.skill
        score = mark(attempt)
        focus = evidence(attempt)
        step = {"skill": skill, "label": LABELS[skill]}
        if score is None:
            if skill == "ee" and not attempt.state.get("production"):
                step.update(kind="practice", reason="La réponse écrite est restée vide.",
                            action="Rédige un texte complet sur un nouveau sujet et demande sa correction.")
            else:
                step.update(kind="feedback", reason="Cette production attend sa correction.",
                            action=("Ajoute la transcription de ton oral ou utilise ton enregistrement, puis demande la correction."
                                    if skill == "eo" else "Ouvre ta réponse du jour 14 et demande sa correction."))
            priorities.append((0, step))
        elif attempt.state.get("overtime"):
            step.update(kind="practice", reason="La réponse finale a été rendue hors temps.",
                        action="Refais un exercice du même type au chronomètre et garde un court moment pour vérifier ta réponse.")
            priorities.append((1, step))
        elif focus:
            step.update(kind="practice", reason=focus["diagnosis"],
                        action=" ".join(filter(None, (focus.get("action"), focus.get("drill")))),
                        check=focus.get("success_check"))
            priorities.append((2, step))

    priorities.sort(key=lambda item: (item[0], SKILLS.index(item[1]["skill"])))
    return [step for _, step in priorities[:3]]
