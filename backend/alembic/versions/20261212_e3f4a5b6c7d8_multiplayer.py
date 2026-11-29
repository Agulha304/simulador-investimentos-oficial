"""Multiplayer, amigos, ações entre jogadores, anúncios de bens e processos de funcionário

Revision ID: e3f4a5b6c7d8
Revises: d2e3f4a5b6c7
"""
import sqlalchemy as sa
from alembic import op

revision = "e3f4a5b6c7d8"
down_revision = "d2e3f4a5b6c7"
branch_labels = None
depends_on = None

MONEY = sa.Numeric(14, 2)


def upgrade() -> None:
    op.add_column("employees", sa.Column("person_id", sa.Integer(), nullable=True))
    op.create_table(
        "friendships",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("account_a_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("account_b_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("requested_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="PENDING"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("account_a_id", "account_b_id", name="uq_friendship_pair"),
    )
    op.create_table(
        "friend_links",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("account_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("token", sa.String(40), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "mp_matches",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("host_account_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("name", sa.String(60), nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="ACTIVE"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "mp_members",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("match_id", sa.Integer(), sa.ForeignKey("mp_matches.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("account_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("game_id", sa.Integer(), sa.ForeignKey("games.id", ondelete="SET NULL")),
        sa.Column("status", sa.String(10), nullable=False, server_default="INVITED"),
        sa.Column("relation", sa.String(10), nullable=False, server_default="NONE"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("match_id", "account_id", name="uq_mp_member"),
    )
    op.create_index("ix_mp_member_game", "mp_members", ["game_id"])
    op.create_table(
        "mp_share_holdings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("holder_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("listing_id", sa.Integer(), sa.ForeignKey("company_listings.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("shares", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("avg_price", MONEY, nullable=False, server_default="0"),
        sa.UniqueConstraint("holder_user_id", "listing_id", name="uq_mp_holding"),
    )
    op.create_table(
        "mp_good_offers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("match_id", sa.Integer(), sa.ForeignKey("mp_matches.id", ondelete="CASCADE"), nullable=False),
        sa.Column("seller_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("good_id", sa.Integer(), sa.ForeignKey("goods.id", ondelete="CASCADE"), nullable=False),
        sa.Column("price", MONEY, nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="OPEN"),
        sa.Column("buyer_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_mp_offer_match", "mp_good_offers", ["match_id", "status"])
    op.create_table(
        "employee_lawsuits",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("job_id", sa.Integer(), sa.ForeignKey("career_jobs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("claim", sa.String(20), nullable=False),
        sa.Column("won", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("award", MONEY, nullable=False, server_default="0"),
        sa.Column("lawyer_cost", MONEY, nullable=False, server_default="0"),
        sa.Column("ref_month", sa.Date(), nullable=False),
        sa.Column("detail", sa.JSON(), nullable=False, server_default="{}"),
    )


def downgrade() -> None:
    for t in ("employee_lawsuits", "mp_good_offers", "mp_share_holdings", "mp_members", "mp_matches", "friend_links", "friendships"):
        op.drop_table(t)
    op.drop_column("employees", "person_id")
