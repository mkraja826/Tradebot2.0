"""Offline policy prototype; no broker or runtime dependencies.

Authenticated owner identity must be supplied by a future trusted API.
No promotion path for new strategies exists in this prototype.
"""
import sqlite3
from pathlib import Path
from contextlib import contextmanager
from types import MappingProxyType

VERSION = "gold-v22-policy.1"
FAMILIES = MappingProxyType({
    "mark_trend_pullback": "enabled",
    "mark_swing_continuation": "enabled",
    "mark_structure_breakout": "enabled",
    "mark_volatility_expansion": "shadow",
    "mark_vwap_mean_reversion": "shadow",
    "mark_opening_range_breakout": "shadow",
})
UNVALIDATED = frozenset(k for k,v in FAMILIES.items() if v == "shadow")
MODES = frozenset(("enabled", "shadow", "paused"))


class PolicyConflict(ValueError):
    pass


class PolicyInvalid(ValueError):
    pass


class Registry:
    def __init__(self, path):
        self.path = path

    @contextmanager
    def transaction(self, write=False, create=False):
        # Only explicit commissioning may create a database. An unavailable
        # dashboard read or edit must not leave an empty authoritative policy.
        uri = Path(self.path).absolute().as_uri() + ("?mode=rwc" if create else "?mode=rw" if write else "?mode=ro")
        db = sqlite3.connect(uri, uri=True, timeout=5, isolation_level=None)
        try:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def initialize(self):
        """Explicit offline setup only; never recreate a corrupt policy."""
        with self.transaction(write=True, create=True) as db:
            db.execute("CREATE TABLE IF NOT EXISTS policy (id INTEGER PRIMARY KEY CHECK(id=1), version TEXT NOT NULL, revision INTEGER NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS mode (family TEXT PRIMARY KEY, value TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS audit (revision INTEGER PRIMARY KEY, actor TEXT NOT NULL, family TEXT NOT NULL, previous TEXT NOT NULL, current TEXT NOT NULL, changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
            head = db.execute("SELECT version,revision FROM policy WHERE id=1").fetchone()
            if head is None:
                if db.execute("SELECT count(*) FROM mode").fetchone()[0] or db.execute("SELECT count(*) FROM audit").fetchone()[0]:
                    raise PolicyInvalid("partial_policy")
                db.execute("INSERT INTO policy VALUES(1,?,0)", (VERSION,))
                db.executemany("INSERT INTO mode VALUES(?,?)", FAMILIES.items())
            return self._read(db)

    @staticmethod
    def _read(db):
        head = db.execute("SELECT version,revision FROM policy WHERE id=1").fetchone()
        modes = dict(db.execute("SELECT family,value FROM mode"))
        if (not head or head[0] != VERSION or type(head[1]) is not int or head[1] < 0
                or set(modes) != set(FAMILIES)
                or any(v not in MODES for v in modes.values())
                or any(modes[k] == "enabled" for k in UNVALIDATED)):
            raise PolicyInvalid("invalid_policy")
        return dict(version=VERSION, revision=head[1], modes=modes)

    def snapshot(self):
        with self.transaction() as db:
            return self._read(db)

    def change(self, family, mode, *, expected_revision, actor):
        """Offline compare-and-swap; actor is an audit label, not authentication."""
        if family not in FAMILIES or mode not in MODES:
            raise PolicyInvalid("unknown_family_or_mode")
        if type(expected_revision) is not int or expected_revision < 0:
            raise PolicyInvalid("invalid_revision")
        if not isinstance(actor,str) or not actor.strip() or len(actor)>128:
            raise PolicyInvalid("invalid_actor")
        if family in UNVALIDATED and mode == "enabled":
            raise PolicyInvalid("promotion_not_implemented")
        with self.transaction(write=True) as db:
            before = self._read(db)
            if before["revision"] != expected_revision:
                raise PolicyConflict("stale_revision")
            old = before["modes"][family]
            if old == mode:
                return before
            revision = expected_revision + 1
            db.execute("UPDATE mode SET value=? WHERE family=?", (mode,family))
            db.execute("UPDATE policy SET revision=? WHERE id=1", (revision,))
            db.execute("INSERT INTO audit(revision,actor,family,previous,current) VALUES(?,?,?,?,?)",
                       (revision,actor,family,old,mode))
            return self._read(db)

    def history(self, *, limit=100, before_revision=None):
        if type(limit) is not int or not 1 <= limit <= 100:
            raise PolicyInvalid("invalid_history_limit")
        if before_revision is not None and (type(before_revision) is not int or before_revision < 1):
            raise PolicyInvalid("invalid_history_revision")
        with self.transaction() as db:
            self._read(db)
            return db.execute("SELECT * FROM (SELECT revision,actor,family,previous,current,changed_at FROM audit WHERE (? IS NULL OR revision < ?) ORDER BY revision DESC LIMIT ?) ORDER BY revision",
                              (before_revision,before_revision,limit)).fetchall()
