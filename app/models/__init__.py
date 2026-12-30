from app.models.tenant import Tenant  # noqa: F401
from app.models.user import User  # noqa: F401
from app.models.superadmin_user import SuperAdminUser  # noqa: F401
from app.models.whatsapp_account import WhatsAppAccount  # noqa: F401
from app.models.customer import Customer  # noqa: F401
from app.models.conversation import Conversation, Message  # noqa: F401
from app.models.messaging_settings import TenantMessagingSettings, MessageSendAudit  # noqa: F401
from app.models.category import Category  # noqa: F401
from app.models.product import Product  # noqa: F401
from app.models.order import Order, OrderItem  # noqa: F401
from app.models.order_commission import OrderCommission  # noqa: F401
from app.models.audit_log import AuditLog  # noqa: F401
from app.models.ecommerce_connection import EcommerceConnection  # noqa: F401
from app.models.knowledge_entry import KnowledgeEntry  # noqa: F401
from app.models.product_complement import ProductComplement  # noqa: F401
from app.models.followup_settings import TenantFollowupSettings  # noqa: F401
from app.models.negotiation_settings import TenantNegotiationSettings  # noqa: F401
from app.models.negotiation import Negotiation  # noqa: F401
from app.models.customer_product_view import CustomerProductView  # noqa: F401
from app.models.llm_usage import LlmBudgetAlert, LlmUsage  # noqa: F401 — lot 50
from app.models.phone_history import PhoneContact, PhoneHistoryMessage  # noqa: F401 — lot 52
from app.models.delivery import Delivery  # noqa: F401
from app.models.product_qr_code import ProductQrCode  # noqa: F401
from app.models.contact_point import ContactPoint  # noqa: F401
from app.models.sales_opportunity import SalesOpportunity  # noqa: F401
from app.models.message_signal import MessageSignal  # noqa: F401
from app.models.handoff_settings import TenantHandoffSettings  # noqa: F401
from app.models.strategy_settings import TenantStrategySettings  # noqa: F401
from app.models.email_campaign import EmailCampaign  # noqa: F401
from app.models.appointment_request import AppointmentRequest  # noqa: F401
from app.models.appointment_settings import TenantAppointmentSettings  # noqa: F401
from app.models.user_session import UserSession  # noqa: F401
from app.models.push_subscription import NotificationState, PushSubscription  # noqa: F401
from app.models.email_verification import EmailVerification  # noqa: F401
from app.models.prospect_profile import ProspectProfile  # noqa: F401

__all__ = [
    "Tenant",
    "User",
    "SuperAdminUser",
    "WhatsAppAccount",
    "Customer",
    "Conversation",
    "Message",
    "TenantMessagingSettings",
    "MessageSendAudit",
    "Category",
    "Product",
    "Order",
    "OrderItem",
    "OrderCommission",
    "AuditLog",
    "EcommerceConnection",
    "KnowledgeEntry",
    "ProductComplement",
    "TenantFollowupSettings",
    "TenantNegotiationSettings",
    "Negotiation",
    "CustomerProductView",
    "LlmUsage",
    "LlmBudgetAlert",
    "Delivery",
    "ProductQrCode",
    "EmailCampaign",
]
from app.models.quote_request import QuoteRequest  # noqa: F401 — lot 53
from app.models.insurance_contract import InsuranceContract  # noqa: F401 — lot 55
from app.models.insurance_complaint import InsuranceComplaint  # noqa: F401 — lot 57
from app.models.prospect import Prospect, ProspectEvent  # noqa: F401 — lot 61
from app.models.prospect import ProspectCampaign, ProspectEmail, ProspectionSettings, ProspectSuppression  # noqa: F401 — lot 62
from app.models.ad_link import AdLink, AdLinkEvent  # noqa: F401 — lot 82
from app.models.inbound_lead import InboundLead, LeadInboxState  # noqa: F401 — lot 83
from app.models.preregistration import PlatformSettings, PreregistrationFile  # noqa: F401 — lot 65
from app.models.monitoring import MonitorIssue, MonitorOccurrence  # noqa: F401 — lot 67
from app.models.whatsapp_template import WhatsAppTemplate  # noqa: F401 — lot 68
from app.models.property_alert import PropertyAlert  # noqa: F401 — lot 80
from app.models.pige import DvfDepartment, DvfSale, PigeListing  # noqa: F401 — lot 81
from app.models.call_consent import CallConsent  # noqa: F401 — lot 165
from app.models.image_job import ImageJob  # noqa: F401 — lot 87
from app.models.catalog_import import CatalogImport  # noqa: F401 — lot 88
from app.models.naomy import (AssistantMessage, AssistantOutbox, NaomyConnection, NaomyEvent, NaomyPairingCode,  # noqa: F401 — lots 89, 92
                              NaomyPairingRequest, NaomyReminder)
from app.models.cart import Cart  # noqa: F401 — lot 95
from app.models.table_qr_code import TableQrCode  # noqa: F401 — lot 108
from app.models.whatsapp_flow import WhatsAppFlow  # noqa: F401 — lot 114
from app.models.magic_login import MagicLogin  # noqa: F401 — lot 118
from app.models.console import ConsoleEvent, ConsoleJump  # noqa: F401 — lot 120
from app.models.sms_message import SmsMessage  # noqa: F401 — lot 135
from app.models.billing_payment import BillingPayment  # noqa: F401 — lot 136
from app.models.software_trial import SoftwareTrialLink  # noqa: F401 — lot 137
from app.models.sector_invitation import SectorInvitation  # noqa: F401 — lot 138
from app.models.training import TrainingLead, TrainingRegistration  # noqa: F401 — lot 139
from app.models.immo100 import AgencyCall, AgencyQrCode, AgencyQrScan, DirectoryAgency, DirectoryAlert, DirectoryClaim, DirectoryImport, DirectoryReport, DirectoryRequest, JournalArticle, AgencyWaitlist, ProspectWave, ProspectWaveMember  # noqa: F401 — lots 140 à 142, 156, 182
from app.services import naomy_bridge as _naomy_bridge  # noqa: F401,E402 — lot 89 : événements Naomy détectés à chaque enregistrement
from app.models.assistant import RelanceItem, Valuation  # noqa: F401 — lot 146
from app.models.phone_agent import CallboxExchange, PhoneAgent, PhoneCall  # noqa: F401  (lots 170, 171)
from app.models.site_widget import SiteWidget  # noqa: F401  (lot 174)
