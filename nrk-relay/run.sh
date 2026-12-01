#!/usr/bin/with-contenv bashio
bashio::log.info "Starting NRK Radio Relay on port $(bashio::config 'port')"
for s in $(bashio::config 'streams|keys'); do
  bashio::log.info "  /$(bashio::config "streams[${s}].path").mp3 -> $(bashio::config "streams[${s}].url")"
done
exec python3 /relay.py
