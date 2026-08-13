SELECT
    pickup_hour,
    pickup_day_of_week,
    pickup_borough,
    pickup_zone,
    COUNT(*)                    AS trip_count,
    AVG(total_amount)           AS avg_fare,
    AVG(trip_distance)          AS avg_distance
FROM {{ ref('int_trips_enriched') }}
GROUP BY pickup_hour, pickup_day_of_week, pickup_borough, pickup_zone
ORDER BY pickup_hour, trip_count DESC
