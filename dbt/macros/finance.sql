{# Yearly mortgage payment per $1 borrowed, on a fixed-rate loan. #}
{% macro annual_debt_constant(rate, years=30) -%}
    (12 * ({{ rate }} / 12.0) / (1 - power(1 + {{ rate }} / 12.0, -12 * {{ years }})))
{%- endmacro %}

{# What is still owed per $1 borrowed, after some years of payments. #}
{% macro loan_left(rate, after_years, years=30) -%}
    ((power(1 + {{ rate }} / 12.0, 12 * {{ years }}) - power(1 + {{ rate }} / 12.0, 12 * {{ after_years }}))
        / (power(1 + {{ rate }} / 12.0, 12 * {{ years }}) - 1))
{%- endmacro %}

{# Offers are made in round steps, always rounded down. #}
{% macro round_down_offer(amount) -%}
    (floor({{ amount }} / {{ var('offer_step') }}) * {{ var('offer_step') }})
{%- endmacro %}
