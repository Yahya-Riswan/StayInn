import { useState } from "react";
import { Outlet, NavLink, useNavigate, useLocation } from "react-router-dom";
import {
  Home, LayoutDashboard, CalendarDays, MapPin, Star,
  MessageSquare, Bell, Settings, LogOut, Search,
  ChevronLeft, ChevronRight, User, Menu, X,
  TrendingUp, Wallet, HelpCircle,
} from "lucide-react";

// ─── Constants ──────────────────────────────────────────────────────────────

const BRAND = "#037ffc";

const PAGE_META = {
  "/dashboard": {
    title: "Front Desk",
    description: "Live room status, check-ins, reservations, and checkout billing.",
    searchPlaceholder: "Search guests, rooms, or reservations...",
  },
  "/dashboard/bookings": {
    title: "Front Desk",
    description: "Live room status, check-ins, reservations, and checkout billing.",
    searchPlaceholder: "Search guests, rooms, or reservations...",
  },
  "/dashboard/properties": {
    title: "Room Configuration",
    description: "Manage rooms, room types, floors, and room readiness.",
    searchPlaceholder: "Search rooms, floors, or room types...",
  },
  "/dashboard/analytics": {
    title: "Pricing Calendar",
    description: "Update daily pricing, default rates, and special date overrides.",
    searchPlaceholder: "Search room types or pricing dates...",
  },
  "/dashboard/reviews": {
    title: "Guests",
    description: "View guest history, outstanding balances, and profile details.",
    searchPlaceholder: "Search guests by name, phone, or stay...",
  },
  "/dashboard/settings": {
    title: "Settings",
    description: "Manage business details, billing style, and staff access.",
    searchPlaceholder: "Search settings, billing, or staff...",
  },
  "/dashboard/messages": {
    title: "Messages",
    description: "Guest messaging tools will appear here.",
    searchPlaceholder: "Search conversations...",
  },
  "/dashboard/payments": {
    title: "Payments",
    description: "Payment reports and reconciliation tools will appear here.",
    searchPlaceholder: "Search payouts or payment records...",
  },
  "/dashboard/help": {
    title: "Help",
    description: "Product guidance and support shortcuts will appear here.",
    searchPlaceholder: "Search help topics...",
  },
};

const getPageMeta = (pathname) => PAGE_META[pathname] || PAGE_META["/dashboard/bookings"];

const NAV_SECTIONS = [
  {
    label: "Operations",
    items: [
      { icon: CalendarDays, label: "Front Desk", description: "Check-ins, room status, and billing", to: "/dashboard/bookings" },
      { icon: Home,         label: "Room Setup",  description: "Rooms, room types, and floors",      to: "/dashboard/properties" },
      { icon: TrendingUp,   label: "Pricing",     description: "Calendar pricing and rate plans",     to: "/dashboard/analytics" },
      { icon: User,         label: "Guests",      description: "Profiles, balances, and stay history", to: "/dashboard/reviews" },
    ],
  },
  {
    label: "System",
    items: [
      { icon: Settings,      label: "Settings", description: "Business details and invoice setup", to: "/dashboard/settings" },
      { icon: MessageSquare, label: "Messages", description: "Guest communication center",         to: "/dashboard/messages", badge: 4 },
      { icon: Wallet,        label: "Payments", description: "Payouts and payment activity",       to: "/dashboard/payments" },
      { icon: HelpCircle,    label: "Help",     description: "Support and onboarding guidance",    to: "/dashboard/help" },
    ],
  },
];

// ─── Sidebar Nav Item ────────────────────────────────────────────────────────

const NavItem = ({ icon, label, description, to, badge, collapsed }) => {
  const Icon = icon;

  return (
    <NavLink
      to={to}
      end={false}
      className={({ isActive }) =>
        `group flex items-start gap-3 px-3 py-2.5 rounded-xl text-sm font-medium
         transition-all duration-150 relative cursor-pointer
         ${isActive
           ? "text-white"
           : "text-slate-500 hover:text-slate-800 hover:bg-slate-100"
         }`
      }
      style={({ isActive }) =>
        isActive ? { background: BRAND } : {}
      }
    >
      <Icon size={16} strokeWidth={1.8} className="shrink-0" />

      {!collapsed && (
        <div className="min-w-0 flex-1">
          <span className="block truncate">{label}</span>
          {description && (
            <span className="block text-[11px] leading-relaxed truncate opacity-80">
              {description}
            </span>
          )}
        </div>
      )}

      {badge && !collapsed && (
        <span
          className="text-[10px] font-bold px-1.5 py-0.5 rounded-full min-w-[18px] text-center"
          style={{ background: "#fee2e2", color: "#dc2626" }}
        >
          {badge}
        </span>
      )}

      {badge && collapsed && (
        <span
          className="absolute top-1.5 right-1.5 w-1.5 h-1.5 rounded-full"
          style={{ background: "#dc2626" }}
        />
      )}

      {collapsed && (
        <div
          className="absolute left-full ml-3 px-2.5 py-1.5 rounded-lg text-xs font-medium
            text-white whitespace-nowrap opacity-0 group-hover:opacity-100 pointer-events-none
            transition-opacity duration-150 z-50"
          style={{ background: "#1e293b" }}
        >
          <div>{label}</div>
          {description && <div className="text-[10px] opacity-80 mt-0.5">{description}</div>}
          <div
            className="absolute right-full top-1/2 -translate-y-1/2 border-4 border-transparent"
            style={{ borderRightColor: "#1e293b" }}
          />
        </div>
      )}
    </NavLink>
  );
};

// ─── Sidebar ─────────────────────────────────────────────────────────────────

const Sidebar = ({ collapsed, setCollapsed, mobileOpen, setMobileOpen }) => {
  const navigate = useNavigate();

  const handleLogout = () => {
    localStorage.removeItem("lastUsername");
    localStorage.removeItem("isFirstTime");
    navigate("/login");
  };

  return (
    <>
      {/* Mobile overlay */}
      {mobileOpen && (
        <div
          className="fixed inset-0 bg-black/30 backdrop-blur-sm z-30 lg:hidden"
          onClick={() => setMobileOpen(false)}
        />
      )}

      <aside
        className={`
          fixed top-0 left-0 h-full z-40 flex flex-col
          border-r border-slate-100 bg-white
          transition-all duration-300 ease-in-out
          ${collapsed ? "w-[68px]" : "w-[220px]"}
          ${mobileOpen ? "translate-x-0" : "-translate-x-full"}
          lg:translate-x-0 lg:relative lg:flex
        `}
        style={{
          boxShadow: "1px 0 0 0 #f1f5f9",
        }}
      >
        {/* Logo */}
        <div
          className={`flex items-center gap-2.5 px-4 h-[60px] border-b border-slate-100 shrink-0
            ${collapsed ? "justify-center" : ""}`}
        >
          <div
            className="w-8 h-8 rounded-xl flex items-center justify-center shrink-0"
            style={{ background: BRAND }}
          >
            <Home size={15} color="#fff" strokeWidth={2.2} />
          </div>
          {!collapsed && (
            <span className="text-base font-bold tracking-tight text-slate-800">
              StayInn
            </span>
          )}
        </div>

        {/* Nav */}
        <nav className="flex-1 overflow-y-auto px-3 py-4 flex flex-col gap-5">
          {NAV_SECTIONS.map(section => (
            <div key={section.label} className="flex flex-col gap-0.5">
              {!collapsed && (
                <p className="text-[9px] font-bold uppercase tracking-widest text-slate-400 px-3 mb-1">
                  {section.label}
                </p>
              )}
              {section.items.map(item => (
                <NavItem
                  key={item.to}
                  {...item}
                  collapsed={collapsed}
                />
              ))}
            </div>
          ))}
        </nav>

        {/* User + Logout */}
        <div className="px-3 py-4 border-t border-slate-100 shrink-0 flex flex-col gap-1">
          {/* User chip */}
          <div
            className={`flex items-center gap-2.5 px-3 py-2 rounded-xl bg-slate-50
              ${collapsed ? "justify-center" : ""}`}
          >
            <div
              className="w-7 h-7 rounded-full flex items-center justify-center text-white text-xs font-bold shrink-0"
              style={{ background: BRAND }}
            >
              {(localStorage.getItem("lastUsername") || "U")[0].toUpperCase()}
            </div>
            {!collapsed && (
              <div className="min-w-0">
                <p className="text-xs font-semibold text-slate-700 truncate">
                  {localStorage.getItem("lastUsername") || "User"}
                </p>
                <p className="text-[10px] text-slate-400">Host</p>
              </div>
            )}
          </div>

          {/* Logout */}
          <button
            onClick={handleLogout}
            className={`flex items-center gap-3 px-3 py-2.5 rounded-xl text-sm font-medium
              text-slate-500 hover:text-red-500 hover:bg-red-50 transition-all duration-150 cursor-pointer
              ${collapsed ? "justify-center" : ""}`}
          >
            <LogOut size={15} strokeWidth={1.8} className="shrink-0" />
            {!collapsed && <span>Log out</span>}
          </button>
        </div>

        {/* Collapse toggle — desktop only */}
        <button
          onClick={() => setCollapsed(c => !c)}
          className="hidden lg:flex absolute -right-3 top-[72px] w-6 h-6 rounded-full
            bg-white border border-slate-200 items-center justify-center
            text-slate-400 hover:text-slate-700 hover:border-slate-300
            transition-all duration-150 cursor-pointer shadow-sm z-50"
        >
          {collapsed ? <ChevronRight size={12} /> : <ChevronLeft size={12} />}
        </button>
      </aside>
    </>
  );
};

// ─── Header ──────────────────────────────────────────────────────────────────

const Header = ({ setMobileOpen }) => {
  const location = useLocation();
  const [searchFocused, setSearchFocused] = useState(false);
  const [notifOpen, setNotifOpen] = useState(false);
  const pageMeta = getPageMeta(location.pathname);

  const NOTIFS = [
    { id: 1, text: "Walk-in room request added for Room 204.", time: "2m ago", unread: true },
    { id: 2, text: "Checkout bill generated for Priya S.", time: "1h ago", unread: true },
    { id: 3, text: "Payment of ₹12,400 recorded in front desk.", time: "3h ago", unread: false },
    { id: 4, text: "Business details were updated in Settings.", time: "Yesterday", unread: false },
  ];

  return (
    <header
      className="min-h-[76px] flex items-center gap-4 px-5 py-3 border-b border-slate-100 bg-white shrink-0 relative z-20"
    >
      {/* Mobile menu button */}
      <button
        onClick={() => setMobileOpen(o => !o)}
        className="lg:hidden p-2 rounded-xl text-slate-500 hover:bg-slate-100 transition-colors cursor-pointer"
      >
        <Menu size={18} />
      </button>

      {/* Page title */}
      <div className="hidden sm:block">
        <h1 className="text-sm font-semibold text-slate-800">
          {pageMeta.title}
        </h1>
        <p className="text-[11px] text-slate-400 mt-0.5">
          {pageMeta.description}
        </p>
      </div>

      {/* Search */}
      <div
        className={`hidden sm:flex items-center gap-2 ml-4 flex-1 max-w-xs px-3 py-2 rounded-xl
          border transition-all duration-200 bg-slate-50
          ${searchFocused ? "border-blue-300 ring-4 ring-blue-50" : "border-slate-200"}`}
      >
        <Search size={14} className="text-slate-400 shrink-0" />
        <input
          type="text"
          placeholder={pageMeta.searchPlaceholder}
          onFocus={() => setSearchFocused(true)}
          onBlur={() => setSearchFocused(false)}
          className="flex-1 bg-transparent text-sm text-slate-700 placeholder:text-slate-300
            outline-none min-w-0"
        />
      </div>

      {/* Right actions */}
      <div className="ml-auto flex items-center gap-1">
        {/* Notification bell */}
        <div className="relative">
          <button
            onClick={() => setNotifOpen(o => !o)}
            className="relative p-2 rounded-xl text-slate-500 hover:bg-slate-100 transition-colors cursor-pointer"
          >
            <Bell size={17} strokeWidth={1.8} />
            <span
              className="absolute top-1.5 right-1.5 w-1.5 h-1.5 rounded-full"
              style={{ background: "#ef4444" }}
            />
          </button>

          {/* Dropdown */}
          {notifOpen && (
            <div
              className="absolute right-0 top-full mt-2 w-72 rounded-2xl border border-slate-100
                bg-white z-50 overflow-hidden"
              style={{ boxShadow: "0 8px 32px -4px rgba(0,0,0,0.12)" }}
            >
              <div className="flex items-center justify-between px-4 py-3 border-b border-slate-100">
                <span className="text-xs font-semibold text-slate-700">Notifications</span>
                <button
                  onClick={() => setNotifOpen(false)}
                  className="text-slate-400 hover:text-slate-600 cursor-pointer"
                >
                  <X size={13} />
                </button>
              </div>
              <div className="max-h-64 overflow-y-auto">
                {NOTIFS.map(n => (
                  <div
                    key={n.id}
                    className={`px-4 py-3 flex gap-3 hover:bg-slate-50 transition-colors
                      ${n.unread ? "bg-blue-50/40" : ""}`}
                  >
                    <div
                      className="w-2 h-2 rounded-full mt-1.5 shrink-0"
                      style={{ background: n.unread ? BRAND : "#e2e8f0" }}
                    />
                    <div className="flex-1 min-w-0">
                      <p className="text-xs text-slate-700 leading-relaxed">{n.text}</p>
                      <p className="text-[10px] text-slate-400 mt-0.5">{n.time}</p>
                    </div>
                  </div>
                ))}
              </div>
              <div className="px-4 py-2.5 border-t border-slate-100">
                <button
                  className="text-[11px] font-semibold w-full text-center transition-colors"
                  style={{ color: BRAND }}
                >
                  View all notifications
                </button>
              </div>
            </div>
          )}
        </div>

        {/* Profile */}
        <button className="flex items-center gap-2 px-2.5 py-1.5 rounded-xl hover:bg-slate-100
          transition-colors cursor-pointer ml-1">
          <div
            className="w-7 h-7 rounded-full flex items-center justify-center text-white text-xs font-bold"
            style={{ background: BRAND }}
          >
            {(localStorage.getItem("lastUsername") || "U")[0].toUpperCase()}
          </div>
          <span className="text-xs font-medium text-slate-700 hidden sm:block">
            {localStorage.getItem("lastUsername") || "User"}
          </span>
        </button>
      </div>
    </header>
  );
};

// ─── Breadcrumb ──────────────────────────────────────────────────────────────

const Breadcrumb = () => {
  const location = useLocation();
  const crumbs = location.pathname
    .split("/")
    .filter(Boolean)
    .map((seg, i, arr) => ({
      label: i === 0 && seg === "dashboard"
        ? "Dashboard"
        : getPageMeta("/" + arr.slice(0, i + 1).join("/")).title,
      to: "/" + arr.slice(0, i + 1).join("/"),
    }));

  return (
    <nav className="flex items-center gap-1.5 text-[11px] text-slate-400">
      {crumbs.map((crumb, i) => (
        <span key={crumb.to} className="flex items-center gap-1.5">
          {i > 0 && <ChevronRight size={10} />}
          <span
            className={i === crumbs.length - 1
              ? "text-slate-600 font-medium"
              : "hover:text-slate-600 transition-colors cursor-pointer"
            }
          >
            {crumb.label}
          </span>
        </span>
      ))}
    </nav>
  );
};

// ─── Dashboard Layout (Root Export) ─────────────────────────────────────────

export default function DashboardLayout() {
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);

  return (
    <div className="h-screen w-screen flex overflow-hidden bg-slate-50">
      {/* Sidebar */}
      <Sidebar
        collapsed={collapsed}
        setCollapsed={setCollapsed}
        mobileOpen={mobileOpen}
        setMobileOpen={setMobileOpen}
      />

      {/* Main */}
      <div className="flex-1 flex flex-col min-w-0 overflow-hidden">
        {/* Top header */}
        <Header setMobileOpen={setMobileOpen} />

        {/* Subheader: breadcrumb */}
        <div className="px-6 py-2.5 border-b border-slate-100 bg-white shrink-0">
          <Breadcrumb />
        </div>

        {/* Page content — Outlet renders here */}
        <main className="flex-1 overflow-y-auto px-6 py-6">
          <Outlet />
        </main>
      </div>
    </div>
  );
}


// ─── Router Setup (copy into your main.jsx / App.jsx) ───────────────────────
//
// import { createBrowserRouter, RouterProvider } from "react-router-dom";
// import DashboardLayout from "./DashboardLayout";
//
// const router = createBrowserRouter([
//   {
//     path: "/dashboard",
//     element: <DashboardLayout />,
//     children: [
//       { index: true,              element: <OverviewPage /> },
//       { path: "bookings",         element: <BookingsPage /> },
//       { path: "properties",       element: <PropertiesPage /> },
//       { path: "analytics",        element: <AnalyticsPage /> },
//       { path: "reviews",          element: <ReviewsPage /> },
//       { path: "messages",         element: <MessagesPage /> },
//       { path: "payments",         element: <PaymentsPage /> },
//       { path: "settings",         element: <SettingsPage /> },
//       { path: "help",             element: <HelpPage /> },
//     ],
//   },
//   { path: "/login", element: <StayyInnLogin /> },
// ]);
//
// export default function App() {
//   return <RouterProvider router={router} />;
// }
