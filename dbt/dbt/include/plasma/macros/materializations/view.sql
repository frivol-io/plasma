{#-
    Materialize a model as a view: the model's SQL is stored in a `<identifier>.view.sql`
    sidecar next to the data files. When another model references the view, the adapter runs
    the stored SQL and binds the result as a table for the referencing query.
-#}
{% materialization view, adapter='plasma' %}

  {%- set target_relation = this.incorporate(type='view') -%}
  {%- set existing_relation = load_cached_relation(this) -%}

  {{ run_hooks(pre_hooks, inside_transaction=False) }}

  {% if existing_relation is not none %}
    {% do adapter.drop_relation(target_relation) %}
  {% endif %}

  {% do store_result('main', adapter.create_view_as(target_relation, sql)) %}

  {{ run_hooks(post_hooks, inside_transaction=False) }}

  {{ return({'relations': [target_relation]}) }}
{% endmaterialization %}
