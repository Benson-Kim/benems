"""Thin controllers, one module per resource: parse a strict DTO, call one service inside the actor's RLS
transaction, and serialize the result. No view writes to a model directly."""
