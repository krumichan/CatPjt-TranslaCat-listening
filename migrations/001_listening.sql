CREATE TABLE listening_mark (
    owner_id BIGINT NOT NULL,
    episode_id VARCHAR(48) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    line_no INT NOT NULL,
    kind VARCHAR(8) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (owner_id, episode_id, line_no, kind),
    KEY ix_listening_recent (owner_id, created_at)
);
