from uuid import UUID

from sqlalchemy import select

from app.models.folder import Folder


def folder_subtree_cte(folder_id: UUID):
    subtree = (
        select(Folder.id.label("id"))
        .where(Folder.id == folder_id)
        .cte("folder_subtree", recursive=True)
    )
    return subtree.union(
        select(Folder.id.label("id")).join(subtree, Folder.parent_id == subtree.c.id)
    )


def folder_ancestors_cte(folder_id: UUID):
    ancestors = (
        select(Folder.id.label("id"), Folder.parent_id.label("parent_id"))
        .where(Folder.id == folder_id)
        .cte("folder_ancestors", recursive=True)
    )
    return ancestors.union(
        select(Folder.id.label("id"), Folder.parent_id.label("parent_id")).join(
            ancestors,
            Folder.id == ancestors.c.parent_id,
        )
    )
