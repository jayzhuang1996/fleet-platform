# Detecting When Data Flow Isn't Working

## Why this matters
If a vehicle goes silent and you don't notice, you lose the data gap forever.
You can't retroactively pull GPS history from a device that was offline.
More importantly, a silent vehicle could mean: device unplugged, breakdown,
GPS antenna cut, or a driver hiding their location.

## The heartbeat monitor query

```sql
-- Vehicles that haven't reported in over 2 hours during business hours
SELECT
    client_id,
    vehicle_id,
    MAX(timestamp)               AS last_seen,
    NOW() - MAX(timestamp)       AS silence_duration
FROM gps_logs
WHERE timestamp > NOW() - INTERVAL '24 hours'
GROUP BY client_id, vehicle_id
HAVING MAX(timestamp) < NOW() - INTERVAL '2 hours'
   AND EXTRACT(HOUR FROM NOW()) BETWEEN 7 AND 20
ORDER BY silence_duration DESC;
```

## What to check

| Signal | Table | What it means |
|---|---|---|
| No GPS pings for 2+ hours during business hours | gps_logs | Device offline or unplugged |
| GPS signal quality drops to 0 | device_status | Antenna damage or jamming |
| Device battery voltage < 11.5V | device_status | Vehicle battery failing |
| toVersion token not advancing | feed_cursors | Polling worker crashed |
| Fault code P0562 | engine_faults | Low system voltage — device may go offline soon |

## dbt model: fct_silent_vehicles

```sql
-- models/marts/fct_silent_vehicles.sql
SELECT
    client_id,
    vehicle_id,
    MAX(timestamp)               AS last_seen,
    NOW() - MAX(timestamp)       AS silence_duration,
    CASE
        WHEN NOW() - MAX(timestamp) > INTERVAL '8 hours'  THEN 'critical'
        WHEN NOW() - MAX(timestamp) > INTERVAL '2 hours'  THEN 'warning'
        ELSE 'ok'
    END                          AS status
FROM gps_logs
WHERE timestamp > NOW() - INTERVAL '7 days'
GROUP BY client_id, vehicle_id
```

Run this model every 30 minutes. Portal shows red badge for critical, yellow for warning.

## Monitoring the polling worker itself

The worker writes a heartbeat row to a `feed_cursors` table after every
successful poll. If `updated_at` on a cursor row is older than 5 minutes,
the worker has crashed or stalled.

```sql
SELECT
    client_id,
    NOW() - updated_at AS worker_silence
FROM feed_cursors
WHERE updated_at < NOW() - INTERVAL '5 minutes';
```

Set up a Railway cron job or a simple health check endpoint that queries
this and pages you if anything is returned.
