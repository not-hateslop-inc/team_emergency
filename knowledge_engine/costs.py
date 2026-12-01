"""Conservative input pricing including default prompt-cache writes."""


def input_price_ceiling(price,ttl='30m'):
    return max(float(price['input']),float(price.get('cache_write_'+ttl,price['input'])))


def usage_cost(usage,price):
    inputs=usage.get('input_tokens',0);outputs=usage.get('output_tokens',0)
    details=usage.get('input_tokens_details') or {}
    if price.get('cache_write_30m') is not None and details.get('cache_write_tokens') is None:
        # Older retained Usage events did not capture cache-write breakdowns.
        # Default TTL was not overridden: price all input as 30-minute writes.
        rate=input_price_ceiling(price)
        value=inputs*rate
        basis='default_30m_all_input_upper_bound_missing_cache_write_breakdown'
    else:
        writes=int(details.get('cache_write_tokens') or 0)
        split=details.get('cache_write_tokens_details') or {}
        long_writes=int(split.get('ttl_12h_tokens') or 0)
        short_writes=int(split.get('ttl_30m_tokens') or max(0,writes-long_writes))
        # Cached reads retain the higher ordinary input rate conservatively.
        value=inputs*float(price['input'])
        value+=short_writes*max(0,float(price.get('cache_write_30m',price['input']))-float(price['input']))
        value+=long_writes*max(0,float(price.get('cache_write_12h',price['input']))-float(price['input']))
        basis='reported_cache_writes_cached_reads_at_ordinary_input_rate'
    return (value+outputs*float(price.get('output',0)))/1e6,basis


def reservation_cost(attempt,price):
    return (attempt['reserved_input_tokens']*max(input_price_ceiling(price),float(attempt.get('input_price_ceiling',0)))+
        attempt['reserved_output_tokens']*float(price.get('output',0)))/1e6
