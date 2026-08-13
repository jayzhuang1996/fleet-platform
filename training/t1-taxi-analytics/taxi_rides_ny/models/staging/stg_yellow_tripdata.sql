SELECT
    "VendorID"              AS vendor_id,
    tpep_pickup_datetime    AS pickup_datetime,
    tpep_dropoff_datetime   AS dropoff_datetime,
    "PULocationID"          AS pickup_location_id,
    "DOLocationID"          AS dropoff_location_id,
    passenger_count,
    trip_distance,
    fare_amount,
    tip_amount,
    total_amount,
    congestion_surcharge,
    "Airport_fee"           AS airport_fee
FROM {{ source('taxi_raw', 'yellow_tripdata') }}
WHERE trip_distance > 0
  AND total_amount > 0
  AND passenger_count > 0
  AND "PULocationID" IS NOT NULL
  AND "DOLocationID" IS NOT NULL
