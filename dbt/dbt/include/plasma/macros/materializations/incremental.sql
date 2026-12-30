{#-
    Materialize an incremental model. The plasma adapter supports only the `append`
    strategy: the model's rows are UNION ALL-ed onto the existing relation's file, which is
    then rewritten. Without an existing relation (or with --full-refresh) the model is
    built as a fresh table via `create_table_as`.
-#}
{% materialization incremental, adapter='plasma' %}

  {%- set target_relation = this.incorporate(type='table') -%}
  {%- set existing_relation = load_cached_relation(this) -%}
  {%- set strategy = config.get('incremental_strategy') or 'append' -%}

  {% if strategy != 'append' %}
    {% do exceptions.raise_compiler_error(
      "The plasma adapter supports only the 'append' incremental_strategy, got '" ~ strategy ~ "'"
    ) %}
  {% endif %}

  {{ run_hooks(pre_hooks, inside_transaction=False) }}

  {% if existing_relation is none or should_full_refresh() %}
    {% if existing_relation is not none %}
      {% do adapter.drop_relation(target_relation) %}
    {% endif %}
    {% do store_result('main', adapter.create_table_as(target_relation, sql)) %}
  {% else %}
    {% do store_result('main', adapter.append_to_relation(target_relation, sql)) %}
  {% endif %}

  {{ run_hooks(post_hooks, inside_transaction=False) }}

  {{ return({'relations': [target_relation]}) }}
{% endmaterialization %}
