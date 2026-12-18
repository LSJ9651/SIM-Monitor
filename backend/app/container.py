from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from .config import Settings
from .crypto import CredentialCipher
from .database import Database
from .security import AuthService
from .services.accounts import AccountService
from .services.backup import BackupService
from .services.dashboard import DashboardService
from .services.notifications import NotificationService
from .services.onboarding import OnboardingService
from .services.query import QueryJobManager, QueryService
from .services.scheduler import SchedulerService
from .services.settings import SettingsService
from .telecom.auth import TelecomAuthSession
from .telecom.client import TelecomClient


@dataclass
class Container:
    settings: Settings
    db: Database
    cipher: CredentialCipher
    auth_service: AuthService
    accounts: AccountService
    notifications: NotificationService
    query_service: QueryService
    query_manager: QueryJobManager
    scheduler_service: SchedulerService
    onboarding: OnboardingService
    backup_service: BackupService
    settings_service: SettingsService
    dashboard: DashboardService


def build_container(
    settings: Settings,
    *,
    query_client_factory: Callable[[], TelecomClient] | None = None,
    onboarding_client_factory: Callable[[], TelecomClient] | None = None,
    auth_factory: Callable[[str], TelecomAuthSession] | None = None,
    scheduler=None,
) -> Container:
    settings.prepare_directories()
    db = Database(settings.database_path)
    db.initialize()
    cipher = CredentialCipher(settings.encryption_key)
    auth_service = AuthService(db, settings)
    accounts = AccountService(db, cipher, settings)
    notifications = NotificationService(db, settings)
    query_service = QueryService(
        db,
        accounts,
        notifications,
        settings,
        client_factory=query_client_factory,
    )
    query_service.recover_interrupted_queries()
    query_manager = QueryJobManager(query_service)
    scheduler_service = SchedulerService(
        db,
        accounts,
        query_manager,
        notifications,
        settings,
        scheduler=scheduler,
    )
    onboarding = OnboardingService(
        db,
        accounts,
        query_service,
        settings,
        auth_factory=auth_factory,
        client_factory=onboarding_client_factory,
    )
    backup_service = BackupService(
        db,
        settings,
        scheduler_service=scheduler_service,
        query_manager=query_manager,
    )
    settings_service = SettingsService(db, settings)
    dashboard = DashboardService(db, accounts, scheduler_service)
    return Container(
        settings=settings,
        db=db,
        cipher=cipher,
        auth_service=auth_service,
        accounts=accounts,
        notifications=notifications,
        query_service=query_service,
        query_manager=query_manager,
        scheduler_service=scheduler_service,
        onboarding=onboarding,
        backup_service=backup_service,
        settings_service=settings_service,
        dashboard=dashboard,
    )
