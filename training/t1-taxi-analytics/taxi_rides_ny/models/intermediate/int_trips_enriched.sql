SELECT
    trips.pickup_datetime,
    trips.dropoff_datetime,
    trips.passenger_count,
    trips.trip_distance,
    trips.fare_amount,
    trips.tip_amount,
    trips.total_amount,
    trips.congestion_surcharge,
    trips.airport_fee,

    trips.pickup_location_id,
    pickup_zones."Borough"  AS pickup_borough,
    pickup_zones."Zone"     AS pickup_zone,

    trips.dropoff_location_id,
    dropoff_zones."Borough" AS dropoff_borough,
    dropoff_zones."Zone"    AS dropoff_zone,

    EXTRACT(HOUR FROM trips.pickup_datetime)        AS pickup_hour,
    EXTRACT(DOW  FROM trips.pickup_datetime)        AS pickup_day_of_week,
    DATE_TRUNC('month', trips.pickup_datetime)      AS pickup_month
FROM {{ ref('stg_yellow_tripdata') }} AS trips
LEFT JOIN {{ ref('taxi_zone_lookup') }} AS pickup_zones
    ON trips.pickup_location_id = pickup_zones."LocationID"
LEFT JOIN {{ ref('taxi_zone_lookup') }} AS dropoff_zones
    ON trips.dropoff_location_id = dropoff_zones."LocationID"
