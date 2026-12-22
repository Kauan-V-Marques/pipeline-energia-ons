{# Generic test: the combination of the given columns is unique (one row per key) #}
{% test unicidade_composta(model, colunas) %}
select {{ colunas | join(', ') }}, count(*) as linhas
from {{ model }}
group by {{ colunas | join(', ') }}
having count(*) > 1
{% endtest %}
