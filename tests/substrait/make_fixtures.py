"""Regenerates the Substrait plans in ``fixtures/import`` with the official ``substrait`` library.

Run from the repo root:

    uv run --with substrait python tests/substrait/make_fixtures.py

The Blood test in ``pkg/planner/substrait/substrait_tests.blood`` reads the generated ``.pb``
files back in, so both directions of the interop are covered: our export parses with the
library (see ``test_substrait_interop.py``), and the library's output imports into a Plasma plan.
"""

import pathlib

from substrait import algebra_pb2, plan_pb2, type_pb2
from substrait.extensions import extensions_pb2

HERE = pathlib.Path(__file__).parent
FIXTURES = HERE / "fixtures" / "import"

COMPARISON_URN = "extension:io.substrait:functions_comparison"
PLASMA_URN = "extension:frivol.io:plasma_functions"


def named_struct(names, types):
    struct = type_pb2.Type.Struct()
    for t in types:
        struct.types.add().CopyFrom(t)
    struct.nullability = type_pb2.Type.Nullability.NULLABILITY_REQUIRED
    schema = type_pb2.NamedStruct()
    schema.names.extend(names)
    schema.struct.CopyFrom(struct)
    return schema


def i32(required=True):
    t = type_pb2.Type()
    t.i32.nullability = (
        type_pb2.Type.Nullability.NULLABILITY_REQUIRED if required else type_pb2.Type.Nullability.NULLABILITY_NULLABLE
    )
    return t


def string(nullable=True):
    t = type_pb2.Type()
    t.string.nullability = (
        type_pb2.Type.Nullability.NULLABILITY_NULLABLE if nullable else type_pb2.Type.Nullability.NULLABILITY_REQUIRED
    )
    return t


def field_ref(index):
    expr = algebra_pb2.Expression()
    ref = expr.selection
    ref.root_reference.SetInParent()
    ref.direct_reference.struct_field.field = index
    return expr


def int_literal(value):
    expr = algebra_pb2.Expression()
    expr.literal.i64 = value
    expr.literal.nullable = False
    return expr


def scalar_call(anchor, args, output):
    call = algebra_pb2.Expression()
    fn = call.scalar_function
    fn.function_reference = anchor
    for arg in args:
        fn.arguments.add().value.CopyFrom(arg)
    fn.output_type.CopyFrom(output)
    return call


def read_rel():
    rel = algebra_pb2.ReadRel()
    rel.common.direct.SetInParent()
    rel.base_schema.CopyFrom(named_struct(["id", "name"], [i32(), string()]))
    rel.named_table.names.append("t")
    return rel


def build_plan():
    plan = plan_pb2.Plan()
    plan.version.major_number = 0
    plan.version.minor_number = 37
    plan.version.patch_number = 0

    urns = plan.extension_urns.add()
    urns.extension_urn_anchor = 1
    urns.urn = COMPARISON_URN
    urns = plan.extension_urns.add()
    urns.extension_urn_anchor = 2
    urns.urn = PLASMA_URN

    decl = plan.extensions.add().extension_function
    decl.extension_urn_reference = 1
    decl.function_anchor = 1
    decl.name = "equal"
    decl = plan.extensions.add().extension_function
    decl.extension_urn_reference = 2
    decl.function_anchor = 2
    decl.name = "upper"

    # SELECT upper(name) FROM t WHERE id = 3
    read = algebra_pb2.Rel()
    read.read.CopyFrom(read_rel())

    filter_rel = algebra_pb2.Rel()
    fr = filter_rel.filter
    fr.common.direct.SetInParent()
    fr.input.CopyFrom(read)
    fr.condition.CopyFrom(scalar_call(1, [field_ref(0), int_literal(3)], i32(False)))

    project = algebra_pb2.Rel()
    pr = project.project
    emit = pr.common.emit
    emit.output_mapping.append(2)
    hint = pr.common.hint
    hint.output_names.append("upper")
    pr.input.CopyFrom(filter_rel)
    pr.expressions.add().CopyFrom(scalar_call(2, [field_ref(1)], string(False)))

    root = plan.relations.add().root
    root.input.CopyFrom(project)
    root.names.append("upper")
    return plan


def main():
    FIXTURES.mkdir(parents=True, exist_ok=True)
    plan = build_plan()
    out = FIXTURES / "filter_project_upper.pb"
    out.write_bytes(plan.SerializeToString())
    print(f"wrote {out} ({out.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
