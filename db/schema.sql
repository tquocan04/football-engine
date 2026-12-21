-- Thông tin trận đấu
CREATE TABLE matches (
    match_id BIGINT PRIMARY KEY,
    competition_id INT NOT NULL,
    season_id INT NOT NULL,
    home_team_id INT NOT NULL,
    home_team_name VARCHAR(100) NOT NULL,
    away_team_id INT NOT NULL,
    away_team_name VARCHAR(100) NOT NULL,
    kickoff_at TIMESTAMPTZ,
    status VARCHAR(20) NOT NULL DEFAULT 'SCHEDULED',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT chk_status_match CHECK (status IN ('SCHEDULED', 'LIVE', 'FINISHED'))
);

-- Append-only Event log
CREATE TABLE match_events(
    event_id UUID PRIMARY KEY,
    match_id BIGINT NOT NULL,
    idempotency_key VARCHAR(100) NOT NULL UNIQUE,
    sequence INT NOT NULL,
    period SMALLINT NOT NULL,                       -- Hiệp đấu
    match_minute SMALLINT NOT NULL,
    second SMALLINT NOT NULL,
    event_type VARCHAR(30) NOT NULL,
    team_id INT,
    player_id INT,
    target_event_id UUID,
    payload JSONB NOT NULL DEFAULT '{}',            
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT fk_match_event_to_match 
            FOREIGN KEY (match_id) 
                REFERENCES matches(match_id),

    CONSTRAINT fk_target_event_id_to_event
            FOREIGN KEY (target_event_id)
                REFERENCES match_events (event_id),

    CONSTRAINT chk_event_type 
            CHECK (event_type 
                IN ('MATCH_START', 'GOAL', 'ASSIST', 'CARD', 'MATCH_END', 'VAR_CANCEL', 'VAR_UPDATE'))
);

-- Trạng thái hiện tại của trận
CREATE TABLE match_snapshots (
    match_id BIGINT PRIMARY KEY,
    home_score SMALLINT NOT NULL DEFAULT 0,
    away_score SMALLINT NOT NULL DEFAULT 0,
    status VARCHAR(20) NOT NULL DEFAULT 'SCHEDULED',
    version INT NOT NULL DEFAULT 0,
    last_event_id UUID,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT fk_snapshot_to_match
        FOREIGN KEY (match_id)
            REFERENCES matches(match_id),

    CONSTRAINT fk_last_event_to_event
        FOREIGN KEY (last_event_id)
            REFERENCES match_events(event_id),

    CONSTRAINT chk_status_match_snapshots CHECK (status IN ('SCHEDULED', 'LIVE', 'FINISHED'))
);

-- BXH live
CREATE TABLE live_standings (
    competition_id INT NOT NULL,
    season_id INT NOT NULL,
    team_id INT NOT NULL,
    team_name VARCHAR(100) NOT NULL,
    played SMALLINT NOT NULL DEFAULT 0,
    won SMALLINT NOT NULL DEFAULT 0,
    drawn SMALLINT NOT NULL DEFAULT 0,
    lost SMALLINT NOT NULL DEFAULT 0,
    goals_for SMALLINT NOT NULL DEFAULT 0,
    goals_against SMALLINT NOT NULL DEFAULT 0,
    goals_difference SMALLINT GENERATED ALWAYS AS (goals_for - goals_against) STORED,   -- Tự tính, không truyền được trực tiếp giá trị
    points SMALLINT NOT NULL DEFAULT 0,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    PRIMARY KEY(competition_id, season_id, team_id)
);

CREATE INDEX idx_match_events_match_seq on match_events(match_id, sequence);