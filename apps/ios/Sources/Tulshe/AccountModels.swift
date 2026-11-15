import Foundation

struct NativePlatformIdentity: Decodable { let client_id: String; let redirect_uri: String; let authorization_endpoint: String; let scope: String }
struct NativeAuthConfig: Decodable { let fixture_login_enabled: Bool; let oidc_enabled: Bool; let platforms: [String: NativePlatformIdentity]; let step_up_methods: [String]; let account_recovery_url: String? }
struct NativeMember: Codable, Identifiable { var id: String { user_id }; let user_id: String; let name: String; var role: String; var daily_spend_ceiling: Int64 }
struct NativeMemberList: Decodable { let items: [NativeMember] }
struct NativeInvite: Decodable, Identifiable { let id: String; let email: String?; let role: String; let expires_at: String; let revoked_at: String?; let accepted_at: String? }
struct NativeInviteList: Decodable { let items: [NativeInvite] }
struct NativeSessionItem: Decodable, Identifiable { let id: String; let current: Bool; let created_at: String; let expires_at: String; let revoked_at: String? }
struct NativeSessionList: Decodable { let items: [NativeSessionItem] }
struct NativeIdentity: Decodable { let issuer: String; let subject: String }
struct NativeIdentityList: Decodable { let items: [NativeIdentity] }
struct NativePolicy: Codable { var name: String; var spend_ceiling: Int64; var monthly_spend_ceiling: Int64; var per_job_spend_ceiling: Int64; var retention_days: Int64?; var provider_allowlist: [String]; var training_opt_in: Bool }
struct NativePlan: Decodable { let credits: Int64; let price_minor: Int64?; let active_jobs: Int64; let retention_days: Int64 }
struct NativePack: Decodable { let id: String; let credits: Int64; let amount_minor: Int64 }
struct NativePlans: Decodable { let currency: String; let price_version: String; let plans: [String: NativePlan]; let packs: [NativePack] }
struct NativeStoreProduct: Decodable { let product_id: String; let store_product_id: String; let amount_minor: Int64; let currency: String }
struct NativeBillingChannel: Decodable { let enabled: Bool; let environment: String; let production_enabled: Bool; let reason: String?; let products: [NativeStoreProduct] }
struct NativeBillingConfig: Decodable { let fixture_enabled: Bool; let channels: [String: NativeBillingChannel]; let owner_token: String }
struct NativeCheckout: Decodable { let transaction_id: String; let product_id: String; let channel: String; let receipt: String?; let url: String?; let status: String }
struct NativeAudit: Decodable, Identifiable { let id: String; let action: String; let created_at: String }
struct NativeAuditList: Decodable { let items: [NativeAudit] }

