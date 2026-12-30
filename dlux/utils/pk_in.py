"""dlux.utils.pk_in — the condition "the record is one of these"."""
import json

from django.core.exceptions import EmptyResultSet
from django.db.models import BooleanField, F
from django.db.models.expressions import Expression
from django.db.models.lookups import In


class PkIn(Expression):
    """``pk IN (...)`` for many keys.

    Whole numbers stand in the SQL itself: PostgreSQL reads them a third faster than parameters.
    Many others go along as one parameter: SQLite takes no more than 32,766 of them, PostgreSQL 65,535.
    """

    conditional = True
    #: More keys than this that are no whole numbers are one parameter.
    FEW = 500

    def __init__(self, keys, column='pk'):
        super().__init__(output_field=BooleanField())
        self.keys, self.column = keys, F(column) if isinstance(column, str) else column

    def get_source_expressions(self):
        return [self.column]

    def set_source_expressions(self, expressions):
        self.column, = expressions

    def as_sql(self, compiler, connection):
        if not self.keys:
            raise EmptyResultSet
        if all(type(key) is int for key in self.keys):
            sql, params = compiler.compile(self.column)
            return f"{sql} IN ({', '.join(map(str, self.keys))})", params
        if len(self.keys) > self.FEW and connection.vendor in ('sqlite', 'postgresql'):
            field, (sql, params) = self.column.output_field, compiler.compile(self.column)
            keys = [field.get_db_prep_value(key, connection) for key in self.keys]
            if connection.vendor == 'postgresql':
                return f'{sql} = ANY(%s::{field.rel_db_type(connection)}[])', [*params, keys]
            if all(isinstance(key, (str, int)) for key in keys):
                return f'{sql} IN (SELECT value FROM json_each(%s))', [*params, json.dumps(keys)]
        return compiler.compile(In(self.column, list(self.keys)))
