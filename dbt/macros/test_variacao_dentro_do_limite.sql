{# Generic test: a percentage-change column stays within +-limite (nulls, e.g. the first year, pass) #}
{% test variacao_dentro_do_limite(model, column_name, limite) %}
select *
from {{ model }}
where abs({{ column_name }}) > {{ limite }}
{% endtest %}
