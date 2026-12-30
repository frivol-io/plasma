{#-
    Materialize a model as a table: one Parquet/CSV file under the data directory.
    The file is (re)written by the adapter's `create_table_as`, which runs the model SQL
    with plasma's `pm.sql` and writes the result with a LazyFrame sink.
-#}
{% materialization table, adapter='plasma' %}

  {%- set target_relation = this.incorporate(type='table') -%}
  {%- set existing_relation = load_cached_relation(this) -%}

  {{ run_hooks(pre_hooks, inside_transaction=False) }}

  {% if existing_relation is not none %}
    {% do adapter.drop_relation(target_relation) %}
  {% endif %}

  {% do store_result('main', adapter.create_table_as(target_relation, sql)) %}

  {{ run_hooks(post_hooks, inside_transaction=False) }}

  {{ return({'relations': [target_relation]}) }}
{% endmaterialization %}
