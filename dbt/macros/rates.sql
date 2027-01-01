{# Monthly payment on each loan size, for a rate given in percent. Empty when the rate is. #}
{% macro monthly_payment(rate, years) -%}
    round(loans.loan_amount * {{ annual_debt_constant('((' ~ rate ~ ') / 100)', years) }} / 12)
{%- endmacro %}
