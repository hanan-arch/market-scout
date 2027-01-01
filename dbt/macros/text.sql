{# Numbers as people read them, for the notes next to each check. #}
{% macro usd(amount) -%}
    (case when round({{ amount }}) < 0 then '-$' else '$' end || format('{:,}', abs(round({{ amount }}))::bigint))
{%- endmacro %}

{% macro pct(share) -%}
    (round(100 * ({{ share }}), 1)::decimal(9, 1)::varchar || '%')
{%- endmacro %}

{# One line of the checklist: pass, warn, fail or unknown, and why. #}
{% macro check(position, name, status, note, caps_verdict=false) -%}
    select property_key, {{ position }} as position, '{{ name }}' as check_name, {{ status }} as status,
        {{ note }} as note, {{ caps_verdict }} as caps_verdict
    from facts
{%- endmacro %}

{# A check no free source can answer. A person looks and writes the answer in checked.csv. #}
{% macro hand_check(position, name, how, caps_verdict=false) -%}
    select f.property_key, {{ position }} as position, '{{ name }}' as check_name,
        coalesce(h.status, 'unknown') as status, coalesce(h.note, 'Not checked yet: {{ how }}') as note,
        {{ caps_verdict }} as caps_verdict
    from facts as f
    left join {{ ref('stg_homes__hand_checks') }} as h
        on f.property_key = h.property_key and h.check_name = '{{ name }}'
{%- endmacro %}

{# A check the public records can answer for some towns. What a person wrote in checked.csv still wins. #}
{% macro answered_by(position, name, status, note, how, caps_verdict=false) -%}
    select f.property_key, {{ position }} as position, '{{ name }}' as check_name,
        coalesce(h.status, {{ status }}, 'unknown') as status,
        coalesce(h.note, {{ note }}, 'Not checked yet: {{ how }}') as note,
        {{ caps_verdict }} as caps_verdict
    from facts as f
    left join {{ ref('stg_homes__hand_checks') }} as h
        on f.property_key = h.property_key and h.check_name = '{{ name }}'
{%- endmacro %}
