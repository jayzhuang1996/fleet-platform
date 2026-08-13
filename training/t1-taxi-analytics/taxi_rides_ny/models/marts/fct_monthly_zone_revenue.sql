SELECT
    pickup_month,
    pickup_borough,
    pickup_zone,
    COUNT(*)                    AS trip_count,
    SUM(total_amount)           AS total_revenue,
    AVG(total_amount)           AS avg_fare,
    AVG(trip_distance)          AS avg_distance,
    SUM(tip_amount)             AS total_tips
FROM {{ ref('int_trips_enriched') }}
GROUP BY pickup_month, pickup_borough, pickup_zone
ORDER BY pickup_month DESC, total_revenue DESC
