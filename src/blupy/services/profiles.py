"""``client.profiles``: the user profile and account profiles."""

from __future__ import annotations

import re

from ..core import blocks, routes
from ..core.blocks import ProfileScope
from ..core.protobuf import Writer
from ..exceptions import NotFoundError
from ..models.account import AccountProfile, ProfileList, UserProfile
from ..models.common import RawResponse
from .base import Service

_TYPE_NAMES = {"personal": 1, "business": 2, "personal-business": 2, "legal": 3}


class ProfileService(Service):
    """Identity and profiles (personal 1, personal-business 2, legal 3)."""

    async def me(self) -> UserProfile:
        """The identity record: username, party id, name, mobile, birth date."""
        return UserProfile.parse(await self._call(routes.PROFILE_GET))

    async def list(self, types: tuple[int, ...] | list[int] | None = None) -> ProfileList:
        """All profiles on the party and the kinds that may still be opened.

        ``types`` filters the profiles locally: the gateway ignores a type
        filter and always returns every profile.
        """
        result = ProfileList.parse(await self._call(routes.PROFILE_LIST))
        if not types:
            return result
        wanted = {int(t) for t in types}
        return ProfileList(
            profiles=tuple(p for p in result.profiles if p.type in wanted),
            kinds=result.kinds,
            raw=result.raw,
        )

    async def scope_for(self, profile: AccountProfile | str | int) -> ProfileScope:
        """Build the scope for a profile.

        ``profile`` may be an :class:`AccountProfile`, a type (``1``/``2``/``3``
        or ``"personal"``/``"business"``/``"legal"``), an 18-digit account
        number, or a profile id (``"main"`` or a UUID).
        """
        if isinstance(profile, AccountProfile):
            chosen: AccountProfile | None = profile
        else:
            listing = await self.list()
            key = str(profile).strip().lower()
            if key in _TYPE_NAMES or re.fullmatch(r"[123]", key):
                wanted = _TYPE_NAMES.get(key) or int(key)
                chosen = next((p for p in listing.profiles if p.type == wanted), None)
            elif re.fullmatch(r"\d{18}", key):
                chosen = next((p for p in listing.profiles if p.account_number == key), None)
            else:
                chosen = next((p for p in listing.profiles if p.id == str(profile)), None)
        if chosen is None or not chosen.id:
            raise NotFoundError(f"no matching profile: {profile!r}")
        return ProfileScope(
            profile_id=chosen.id,
            profile_type=chosen.type or 1,
            account_number=str(chosen.account_number) if chosen.account_number else None,
        )

    async def use(self, profile: AccountProfile | str | int) -> ProfileScope:
        """Make ``profile`` the default scope for later calls and persist it.

        Data routes are scoped by the account number in the request, so this
        needs no new token.
        """
        scope = await self.scope_for(profile)
        await self._ctx.auth.set_scope(scope)
        return scope

    async def business_scope(self) -> ProfileScope:
        """The scope of the business profile (type 2)."""
        return await self.scope_for(2)

    async def switch(self, profile_id: str) -> RawResponse:
        """Call ``account-profile/profile/switch``.

        In the app this is navigation only: the reply is a deep link carrying
        the profile id, not a new token. Its layout is undocumented, so the
        reply is returned raw. Use :meth:`use` to scope later calls.
        """
        state = await self._ctx.auth.ensure()
        extra = (
            Writer().bytes(2, blocks.device_id_bytes(state.device_id)).text(3, profile_id).build()
        )
        return RawResponse(
            routes.PROFILE_SWITCH.path, await self._call(routes.PROFILE_SWITCH, extra)
        )
