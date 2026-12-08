from jsonschema import Draft202012Validator
from backend.app.ai.assistant import model_schema
from backend.app.figures.contracts import PlotSpec,PlotSeries


def test_schema_conversion_preserves_actual_title_property_names():
    spec=PlotSpec(title='Actual title',series=[PlotSeries(data_id='a'*64,x='x',y='y')])
    schema=model_schema(PlotSpec)
    assert 'title' in schema['properties']
    Draft202012Validator(schema).validate(spec.model_dump(mode='json'))
