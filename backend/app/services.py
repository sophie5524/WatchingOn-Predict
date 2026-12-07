
def train_personal(db: Session, user_id: int, new_detection: Detection | None = None):
    pm = db.query(PersonalModel).filter_by(user_id=user_id).first()
    if not pm:
        pm = PersonalModel(user_id=user_id)

    dets = (
        db.query(Detection)
        .filter(
            Detection.user_id == user_id,
            Detection.status.in_(["저장됨", "자동저장됨"])
        )
        .all()
    )

    mats, new_hours = [], 0.0

    for d in dets:
        # 현재 유효한 오류 구간
        active_errors = (
            db.query(ErrorInterval)
            .filter_by(detection_id=d.id, deleted=False)
            .all()
        )

        # 사용자가 삭제한 AI 오류 구간
        # 삭제된 AI 오류는 사용자가 정상으로 판단한 구간으로 취급
        cleared_ai_errors = (
            db.query(ErrorInterval)
            .filter_by(
                detection_id=d.id,
                source="AI탐지",
                deleted=True
            )
            .all()
        )

        rows = (
            db.query(Measurement)
            .filter_by(detection_id=d.id)
            .order_by(Measurement.ts)
            .all()
        )

        normal = []

        for r in rows:
            # 아직 유효한 오류 구간에 포함되는 데이터는 제외
            in_active_error = any(
                e.start <= r.ts <= e.end
                for e in active_errors
            )

            if in_active_error:
                continue

            # 사용자가 AI 오류에서 제외한 구간인지 확인
            in_cleared_error = any(
                e.start <= r.ts <= e.end
                for e in cleared_ai_errors
            )

            # 일반 정상 데이터 또는 사용자가 정상으로 인정한 데이터
            if (
                r.risk is None
                or r.risk < config.RISK_ALERT
                or in_cleared_error
            ):
                normal.append(r)

        if new_detection is not None and d.id == new_detection.id:
            new_hours = len(normal) * config.INTERVAL_SEC / 3600

        if len(normal) >= config.WINDOW:
            mats.append(
                ai.windows_from_matrix(ai.to_matrix(normal))
            )

    pm.train_hours = round(
        (pm.train_hours or 0) + new_hours, 2
    )

    X = np.vstack(mats) if mats else np.empty((0, 18))

    # 정상 데이터 2시간 이상 + 학습 윈도우 200개 이상
    if (
        pm.train_hours >= config.PERSONAL_MIN_HOURS
        and len(X) >= 200
    ):
        pm.version = (pm.version or 0) + 1

        b = ai.train_bundle(X)

        pm.model_path = ai.save_bundle(
            b, user_id, pm.version
        )

        pm.normal_dist = [
            round(v, 4) for v in b.dist[::50]
        ]

        pm.trained_at = datetime.utcnow()
        pm.active = True

    db.add(pm)
    db.commit()
