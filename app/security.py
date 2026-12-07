"""Login limits shared by every application worker."""

import hashlib
import hmac
from datetime import datetime, timezone


def reserve_login_attempt(conn, secret_key, email, ip, window_seconds, account_limit, ip_limit):
    # Store only keyed digests, never email addresses or IPs.
    limits = {
        hmac.new(secret_key.encode(), ('email:' + email).encode(), hashlib.sha256).hexdigest(): account_limit,
        hmac.new(secret_key.encode(), ('ip:' + ip).encode(), hashlib.sha256).hexdigest(): ip_limit,
    }
    blocked_until = []
    with conn.cursor() as cur:
        cur.execute("""
            delete from login_attempts
            where window_started < current_timestamp - make_interval(secs => %s)
        """, (max(window_seconds * 2, 86400),))
        for bucket, limit in sorted(limits.items()):
            cur.execute("""
                insert into login_attempts (bucket, attempts, window_started)
                values (%s, 1, current_timestamp)
                on conflict (bucket) do update set
                    attempts = case
                        when login_attempts.window_started <= current_timestamp - make_interval(secs => %s)
                        then 1 else least(login_attempts.attempts + 1, %s)
                    end,
                    window_started = case
                        when login_attempts.window_started <= current_timestamp - make_interval(secs => %s)
                        then current_timestamp else login_attempts.window_started
                    end
                returning attempts, window_started
            """, (bucket, window_seconds, limit + 1, window_seconds))
            attempt = cur.fetchone()
            if attempt['attempts'] > limit:
                blocked_until.append(attempt['window_started'].timestamp() + window_seconds)

    if blocked_until:
        return max(1, int(max(blocked_until) - datetime.now(timezone.utc).timestamp()) + 1)
    return 0
