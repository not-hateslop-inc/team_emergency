"""Small, closed subset of JSON Schema for trusted tool contracts; fail on unknown keywords."""
import math


def validate(value,schema,path='$'):
    supported={'type','properties','required','additionalProperties','items','enum','minimum','maximum','maxItems','maxLength','description'}
    if set(schema)-supported:raise ValueError('Unsupported schema keyword')
    types={'object':dict,'array':list,'string':str,'number':(int,float),'integer':int,'boolean':bool,'null':type(None)}
    kind=schema.get('type')
    if kind and (kind not in types or not isinstance(value,types[kind]) or kind in ('number','integer') and isinstance(value,bool)):
        raise ValueError(f'{path}: expected {kind}')
    if isinstance(value,float) and not math.isfinite(value):raise ValueError('Nonfinite value')
    if 'enum' in schema and value not in schema['enum']:raise ValueError(f'{path}: value outside enum')
    if isinstance(value,dict):
        properties=schema.get('properties',{})
        if set(schema.get('required',[]))-set(value):raise ValueError(f'{path}: required input missing')
        if schema.get('additionalProperties') is False and set(value)-set(properties):raise ValueError(f'{path}: unexpected input')
        for key,child in value.items():
            if key in properties:validate(child,properties[key],path+'.'+key)
    if isinstance(value,list):
        if len(value)>schema.get('maxItems',10000):raise ValueError('Too many records')
        for i,child in enumerate(value):validate(child,schema.get('items',{}),path+f'[{i}]')
    if isinstance(value,str) and len(value)>schema.get('maxLength',500000):raise ValueError('Text too long')
    if isinstance(value,(int,float)) and not isinstance(value,bool):
        if value<schema.get('minimum',float('-inf')) or value>schema.get('maximum',float('inf')):raise ValueError('Value outside bounds')
    return value
