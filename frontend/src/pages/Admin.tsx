/**
 * EAIP Admin Dashboard
 * 
 * Admin interface for user management and analytics.
 */

import { useState, useEffect, useMemo } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuthStore } from '@/stores/authStore';
import {
  eaipAdminApi,
  EaipAdminUser,
  EaipAnalytics,
} from '@/lib/eaipApi';
import {
  Users,
  BarChart3,
  Activity,
  FileText,
  DollarSign,
  Clock,
  TrendingUp,
  ChevronLeft,
  Plus,
  Search,
  Edit2,
  Trash2,
  Shield,
  Loader2,
  X,
  AlertTriangle,
  Filter,
  ChevronDown,
  ChevronUp,
  Download,
  UserCheck,
  UserX,
  Eye,
  RefreshCw,
  CheckSquare,
  Square,
  ChevronsLeft,
  ChevronsRight,
  ArrowUpDown,
  Mail,
  Building2,
  Calendar,
  Key,
  ShieldCheck,
  ShieldAlert,
  Settings,
  Sun,
  Moon,
  Monitor,
  Type,
  Palette,
  RotateCcw,
  Check,
  Cloud,
} from 'lucide-react';
import { useSettingsStore, Theme } from '@/stores/settingsStore';
import clsx from 'clsx';

// User form data type
interface UserFormData {
  email: string;
  password: string;
  name: string;
  department: string;
  role_title: string;
  role_level: number;
  access_level: string;
  is_dept_admin: boolean;
  is_super_admin: boolean;
  is_active: boolean;
}

// Sorting types
type SortField = 'name' | 'email' | 'department' | 'role_level' | 'access_level' | 'created_at' | 'last_active';
type SortOrder = 'asc' | 'desc';

// Filter types
interface UserFilters {
  department: string;
  accessLevel: string;
  status: 'all' | 'active' | 'inactive';
  adminType: 'all' | 'super' | 'dept' | 'regular';
}

type Tab = 'analytics' | 'users' | 'audit' | 'settings';

export function Admin() {
  const { user } = useAuthStore();
  const navigate = useNavigate();
  const [activeTab, setActiveTab] = useState<Tab>('analytics');
  const [analytics, setAnalytics] = useState<EaipAnalytics | null>(null);
  const [users, setUsers] = useState<EaipAdminUser[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [searchQuery, setSearchQuery] = useState('');

  useEffect(() => {
    if (!user?.is_super_admin && !user?.is_dept_admin) {
      navigate('/chat');
      return;
    }

    loadData();
  }, [activeTab]);

  async function loadData() {
    setIsLoading(true);
    try {
      if (activeTab === 'analytics') {
        const data = await eaipAdminApi.getAnalytics(30);
        setAnalytics(data);
      } else if (activeTab === 'users') {
        const data = await eaipAdminApi.listUsers();
        setUsers(data.users);
      }
    } catch (error) {
      console.error('Failed to load admin data:', error);
    } finally {
      setIsLoading(false);
    }
  }

  const filteredUsers = users.filter(
    (u) =>
      u.name.toLowerCase().includes(searchQuery.toLowerCase()) ||
      u.email.toLowerCase().includes(searchQuery.toLowerCase())
  );

  return (
    <div className="min-h-screen bg-background text-foreground">
      {/* Header */}
      <header className="h-16 border-b border-border flex items-center px-6 gap-4">
        <button
          onClick={() => navigate('/chat')}
          className="p-2 rounded-lg hover:bg-muted"
        >
          <ChevronLeft className="w-5 h-5" />
        </button>
        <Shield className="w-6 h-6 text-blue-400" />
        <h1 className="text-xl font-semibold">Admin Dashboard</h1>
      </header>

      <div className="flex">
        {/* Sidebar */}
        <aside className="w-64 border-r border-border min-h-[calc(100vh-4rem)]">
          <nav className="p-4 space-y-1">
            {[
              { id: 'analytics' as Tab, icon: BarChart3, label: 'Analytics' },
              { id: 'users' as Tab, icon: Users, label: 'Users' },
              { id: 'audit' as Tab, icon: Activity, label: 'Audit Log' },
              { id: 'settings' as Tab, icon: Settings, label: 'Settings' },
            ].map((item) => (
              <button
                key={item.id}
                onClick={() => setActiveTab(item.id)}
                className={clsx(
                  'w-full flex items-center gap-3 px-4 py-3 rounded-xl text-left transition-colors',
                  activeTab === item.id
                    ? 'bg-blue-500/20 text-blue-400'
                    : 'hover:bg-muted text-muted-foreground'
                )}
              >
                <item.icon className="w-5 h-5" />
                {item.label}
              </button>
            ))}
          </nav>
        </aside>

        {/* Main Content */}
        <main className="flex-1 p-6">
          {isLoading ? (
            <div className="flex items-center justify-center h-64">
              <Loader2 className="w-8 h-8 animate-spin text-blue-400" />
            </div>
          ) : activeTab === 'analytics' && analytics ? (
            <AnalyticsView analytics={analytics} />
          ) : activeTab === 'users' ? (
            <UsersView
              users={filteredUsers}
              searchQuery={searchQuery}
              onSearchChange={setSearchQuery}
              onRefresh={loadData}
            />
          ) : activeTab === 'settings' ? (
            <SettingsView />
          ) : (
            <AuditLogView />
          )}
        </main>
      </div>
    </div>
  );
}

function AnalyticsView({ analytics }: { analytics: EaipAnalytics }) {
  return (
    <div className="space-y-6">
      <h2 className="text-2xl font-semibold">Analytics Overview</h2>
      <p className="text-muted-foreground">{analytics.period}</p>

      {/* Stats Grid */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
        {[
          {
            icon: Activity,
            label: 'Total Queries',
            value: analytics.total_queries.toLocaleString(),
            color: 'text-blue-400 bg-blue-500/20',
          },
          {
            icon: Users,
            label: 'Active Users',
            value: analytics.total_users.toLocaleString(),
            color: 'text-emerald-400 bg-emerald-500/20',
          },
          {
            icon: FileText,
            label: 'Documents',
            value: analytics.total_documents.toLocaleString(),
            color: 'text-purple-400 bg-purple-500/20',
          },
          {
            icon: DollarSign,
            label: 'Total Cost',
            value: `$${analytics.total_cost_usd.toFixed(2)}`,
            color: 'text-amber-400 bg-amber-500/20',
          },
        ].map((stat) => (
          <div
            key={stat.label}
            className="bg-card rounded-xl p-6 border border-border"
          >
            <div className={clsx('w-12 h-12 rounded-xl flex items-center justify-center mb-4', stat.color)}>
              <stat.icon className="w-6 h-6" />
            </div>
            <p className="text-muted-foreground text-sm">{stat.label}</p>
            <p className="text-2xl font-semibold mt-1">{stat.value}</p>
          </div>
        ))}
      </div>

      {/* Charts Row */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Queries by Engine */}
        <div className="bg-card rounded-xl p-6 border border-border">
          <h3 className="font-semibold mb-4">Queries by Engine</h3>
          <div className="space-y-3">
            {Object.entries(analytics.queries_by_engine).map(([engine, count]) => {
              const total = Object.values(analytics.queries_by_engine).reduce((a, b) => a + b, 0);
              const percentage = total > 0 ? (count / total) * 100 : 0;
              return (
                <div key={engine}>
                  <div className="flex justify-between text-sm mb-1">
                    <span className="capitalize">{engine}</span>
                    <span>{count}</span>
                  </div>
                  <div className="h-2 bg-muted rounded-full overflow-hidden">
                    <div
                      className="h-full bg-blue-500 rounded-full"
                      style={{ width: `${percentage}%` }}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        {/* Queries by Department */}
        <div className="bg-card rounded-xl p-6 border border-border">
          <h3 className="font-semibold mb-4">Queries by Department</h3>
          <div className="space-y-3">
            {Object.entries(analytics.queries_by_department).map(([dept, count]) => {
              const total = Object.values(analytics.queries_by_department).reduce((a, b) => a + b, 0);
              const percentage = total > 0 ? (count / total) * 100 : 0;
              return (
                <div key={dept}>
                  <div className="flex justify-between text-sm mb-1">
                    <span>{dept}</span>
                    <span>{count}</span>
                  </div>
                  <div className="h-2 bg-muted rounded-full overflow-hidden">
                    <div
                      className="h-full bg-emerald-500 rounded-full"
                      style={{ width: `${percentage}%` }}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </div>

      {/* Additional Stats */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <div className="bg-card rounded-xl p-6 border border-border">
          <div className="flex items-center gap-3 text-amber-400 mb-2">
            <Clock className="w-5 h-5" />
            <span className="font-medium">Avg Latency</span>
          </div>
          <p className="text-2xl font-semibold">{analytics.avg_latency_ms.toFixed(0)} ms</p>
        </div>
        <div className="bg-card rounded-xl p-6 border border-border">
          <div className="flex items-center gap-3 text-emerald-400 mb-2">
            <TrendingUp className="w-5 h-5" />
            <span className="font-medium">Cache Hit Rate</span>
          </div>
          <p className="text-2xl font-semibold">{analytics.cache_hit_rate.toFixed(1)}%</p>
        </div>
        <div className="bg-card rounded-xl p-6 border border-border">
          <div className="flex items-center gap-3 text-purple-400 mb-2">
            <Activity className="w-5 h-5" />
            <span className="font-medium">Top Intent</span>
          </div>
          <p className="text-2xl font-semibold capitalize">
            {analytics.top_intents[0]?.intent || 'N/A'}
          </p>
        </div>
      </div>
    </div>
  );
}

// Password strength calculator
function getPasswordStrength(password: string): { score: number; label: string; color: string } {
  let score = 0;
  if (password.length >= 8) score++;
  if (password.length >= 12) score++;
  if (/[a-z]/.test(password) && /[A-Z]/.test(password)) score++;
  if (/\d/.test(password)) score++;
  if (/[^a-zA-Z0-9]/.test(password)) score++;

  if (score <= 1) return { score, label: 'Weak', color: 'bg-red-500' };
  if (score <= 2) return { score, label: 'Fair', color: 'bg-orange-500' };
  if (score <= 3) return { score, label: 'Good', color: 'bg-yellow-500' };
  if (score <= 4) return { score, label: 'Strong', color: 'bg-emerald-500' };
  return { score, label: 'Very Strong', color: 'bg-green-500' };
}

// Format date helper
function formatDate(dateStr: string | null | undefined): string {
  if (!dateStr) return 'Never';
  const date = new Date(dateStr);
  return date.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
}

function UsersView({
  users,
  searchQuery,
  onSearchChange,
  onRefresh,
}: {
  users: EaipAdminUser[];
  searchQuery: string;
  onSearchChange: (q: string) => void;
  onRefresh: () => void;
}) {
  const { user: currentUser } = useAuthStore();
  
  // Modal states
  const [showModal, setShowModal] = useState(false);
  const [editingUser, setEditingUser] = useState<EaipAdminUser | null>(null);
  const [deleteConfirm, setDeleteConfirm] = useState<EaipAdminUser | null>(null);
  const [detailsUser, setDetailsUser] = useState<EaipAdminUser | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);

  // Advanced features states
  const [showFilters, setShowFilters] = useState(false);
  const [filters, setFilters] = useState<UserFilters>({
    department: '',
    accessLevel: '',
    status: 'all',
    adminType: 'all',
  });
  const [sortField, setSortField] = useState<SortField>('name');
  const [sortOrder, setSortOrder] = useState<SortOrder>('asc');
  const [selectedUsers, setSelectedUsers] = useState<Set<string>>(new Set());
  const [currentPage, setCurrentPage] = useState(1);

  const pageSize = 10;

  const defaultFormData: UserFormData = {
    email: '',
    password: '',
    name: '',
    department: '',
    role_title: '',
    role_level: 1,
    access_level: 'L1',
    is_dept_admin: false,
    is_super_admin: false,
    is_active: true,
  };

  const [formData, setFormData] = useState<UserFormData>(defaultFormData);

  // Extract unique departments for filter dropdown
  const departments = useMemo(() => {
    const depts = [...new Set(users.map(u => u.department))].sort();
    return depts;
  }, [users]);

  // Apply filters and sorting
  const processedUsers = useMemo(() => {
    let result = [...users];

    // Apply filters
    if (filters.department) {
      result = result.filter(u => u.department === filters.department);
    }
    if (filters.accessLevel) {
      result = result.filter(u => u.access_level === filters.accessLevel);
    }
    if (filters.status !== 'all') {
      result = result.filter(u => filters.status === 'active' ? u.is_active : !u.is_active);
    }
    if (filters.adminType !== 'all') {
      if (filters.adminType === 'super') {
        result = result.filter(u => u.is_super_admin);
      } else if (filters.adminType === 'dept') {
        result = result.filter(u => u.is_dept_admin && !u.is_super_admin);
      } else {
        result = result.filter(u => !u.is_super_admin && !u.is_dept_admin);
      }
    }

    // Apply sorting
    result.sort((a, b) => {
      let comparison = 0;
      switch (sortField) {
        case 'name':
          comparison = a.name.localeCompare(b.name);
          break;
        case 'email':
          comparison = a.email.localeCompare(b.email);
          break;
        case 'department':
          comparison = a.department.localeCompare(b.department);
          break;
        case 'role_level':
          comparison = a.role_level - b.role_level;
          break;
        case 'access_level':
          comparison = a.access_level.localeCompare(b.access_level);
          break;
        case 'created_at':
          comparison = new Date(a.created_at).getTime() - new Date(b.created_at).getTime();
          break;
        case 'last_active':
          const aTime = a.last_active ? new Date(a.last_active).getTime() : 0;
          const bTime = b.last_active ? new Date(b.last_active).getTime() : 0;
          comparison = aTime - bTime;
          break;
      }
      return sortOrder === 'asc' ? comparison : -comparison;
    });

    return result;
  }, [users, filters, sortField, sortOrder]);

  // Pagination
  const totalPages = Math.ceil(processedUsers.length / pageSize);
  const paginatedUsers = processedUsers.slice((currentPage - 1) * pageSize, currentPage * pageSize);

  // User stats
  const userStats = useMemo(() => ({
    total: users.length,
    active: users.filter(u => u.is_active).length,
    inactive: users.filter(u => !u.is_active).length,
    superAdmins: users.filter(u => u.is_super_admin).length,
    deptAdmins: users.filter(u => u.is_dept_admin && !u.is_super_admin).length,
  }), [users]);

  // Clear success message after 3 seconds
  useEffect(() => {
    if (successMessage) {
      const timer = setTimeout(() => setSuccessMessage(null), 3000);
      return () => clearTimeout(timer);
    }
  }, [successMessage]);

  const openCreateModal = () => {
    setEditingUser(null);
    setFormData(defaultFormData);
    setError(null);
    setShowModal(true);
  };

  const openEditModal = (user: EaipAdminUser) => {
    setEditingUser(user);
    setFormData({
      email: user.email,
      password: '',
      name: user.name,
      department: user.department,
      role_title: user.role_title,
      role_level: user.role_level,
      access_level: user.access_level,
      is_dept_admin: user.is_dept_admin,
      is_super_admin: user.is_super_admin,
      is_active: user.is_active,
    });
    setError(null);
    setShowModal(true);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsSubmitting(true);
    setError(null);

    try {
      if (editingUser) {
        const updateData: Record<string, unknown> = {
          name: formData.name,
          department: formData.department,
          role_title: formData.role_title,
          role_level: formData.role_level,
          access_level: formData.access_level,
          is_dept_admin: formData.is_dept_admin,
          is_super_admin: formData.is_super_admin,
          is_active: formData.is_active,
        };
        if (formData.password) {
          updateData.password = formData.password;
        }
        await eaipAdminApi.updateUser(editingUser.id, updateData);
        setSuccessMessage(`User "${formData.name}" updated successfully`);
      } else {
        await eaipAdminApi.createUser({
          email: formData.email,
          password: formData.password,
          name: formData.name,
          department: formData.department,
          role_title: formData.role_title,
          role_level: formData.role_level,
          access_level: formData.access_level,
        });
        setSuccessMessage(`User "${formData.name}" created successfully`);
      }
      setShowModal(false);
      onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Operation failed');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleDelete = async () => {
    if (!deleteConfirm) return;
    setIsSubmitting(true);
    setError(null);

    try {
      await eaipAdminApi.deleteUser(deleteConfirm.id);
      setSuccessMessage(`User "${deleteConfirm.name}" deleted successfully`);
      setDeleteConfirm(null);
      setSelectedUsers(prev => {
        const next = new Set(prev);
        next.delete(deleteConfirm.id);
        return next;
      });
      onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Delete failed');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleToggleStatus = async (user: EaipAdminUser) => {
    try {
      await eaipAdminApi.updateUser(user.id, { is_active: !user.is_active });
      setSuccessMessage(`User "${user.name}" ${user.is_active ? 'deactivated' : 'activated'}`);
      onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Status update failed');
    }
  };

  const handleSort = (field: SortField) => {
    if (sortField === field) {
      setSortOrder(sortOrder === 'asc' ? 'desc' : 'asc');
    } else {
      setSortField(field);
      setSortOrder('asc');
    }
  };

  const handleSelectAll = () => {
    if (selectedUsers.size === paginatedUsers.length) {
      setSelectedUsers(new Set());
    } else {
      setSelectedUsers(new Set(paginatedUsers.map(u => u.id)));
    }
  };

  const handleSelectUser = (userId: string) => {
    setSelectedUsers(prev => {
      const next = new Set(prev);
      if (next.has(userId)) {
        next.delete(userId);
      } else {
        next.add(userId);
      }
      return next;
    });
  };

  const handleBulkActivate = async () => {
    setIsSubmitting(true);
    try {
      await Promise.all(
        Array.from(selectedUsers).map(id => eaipAdminApi.updateUser(id, { is_active: true }))
      );
      setSuccessMessage(`${selectedUsers.size} users activated`);
      setSelectedUsers(new Set());
      onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Bulk activation failed');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleBulkDeactivate = async () => {
    setIsSubmitting(true);
    try {
      await Promise.all(
        Array.from(selectedUsers).map(id => eaipAdminApi.updateUser(id, { is_active: false }))
      );
      setSuccessMessage(`${selectedUsers.size} users deactivated`);
      setSelectedUsers(new Set());
      onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Bulk deactivation failed');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleExportCSV = () => {
    const headers = ['Name', 'Email', 'Department', 'Role', 'Level', 'Access', 'Status', 'Admin Type', 'Created', 'Last Active'];
    const csvData = processedUsers.map(u => [
      u.name,
      u.email,
      u.department,
      u.role_title,
      u.role_level,
      u.access_level,
      u.is_active ? 'Active' : 'Inactive',
      u.is_super_admin ? 'Super Admin' : u.is_dept_admin ? 'Dept Admin' : 'Regular',
      formatDate(u.created_at),
      formatDate(u.last_active),
    ]);
    
    const csv = [headers, ...csvData].map(row => row.map(cell => `"${cell}"`).join(',')).join('\n');
    const blob = new Blob([csv], { type: 'text/csv' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `users_export_${new Date().toISOString().split('T')[0]}.csv`;
    a.click();
    URL.revokeObjectURL(url);
    setSuccessMessage('Users exported successfully');
  };

  const clearFilters = () => {
    setFilters({ department: '', accessLevel: '', status: 'all', adminType: 'all' });
    onSearchChange('');
    setCurrentPage(1);
  };

  const hasActiveFilters = filters.department || filters.accessLevel || filters.status !== 'all' || filters.adminType !== 'all' || searchQuery;

  const SortIcon = ({ field }: { field: SortField }) => (
    <span className="inline-flex ml-1">
      {sortField === field ? (
        sortOrder === 'asc' ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />
      ) : (
        <ArrowUpDown className="w-4 h-4 opacity-40" />
      )}
    </span>
  );

  return (
    <div className="space-y-6">
      {/* Success Message */}
      {successMessage && (
        <div className="fixed top-4 right-4 z-50 px-4 py-3 rounded-xl bg-emerald-500/20 border border-emerald-500/50 text-emerald-400 flex items-center gap-2 animate-in fade-in slide-in-from-top-2">
          <UserCheck className="w-5 h-5" />
          {successMessage}
        </div>
      )}

      {/* Header */}
      <div className="flex items-center justify-between flex-wrap gap-4">
        <div>
          <h2 className="text-2xl font-semibold">User Management</h2>
          <p className="text-sm text-muted-foreground mt-1">
            {processedUsers.length} of {users.length} users
            {hasActiveFilters && ' (filtered)'}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={onRefresh}
            className="p-2.5 rounded-xl bg-card border border-border hover:bg-muted transition-colors"
            title="Refresh"
          >
            <RefreshCw className="w-5 h-5" />
          </button>
          <button
            onClick={handleExportCSV}
            className="flex items-center gap-2 px-4 py-2.5 rounded-xl bg-card border border-border hover:bg-muted transition-colors"
          >
            <Download className="w-5 h-5" />
            Export
          </button>
          {currentUser?.is_super_admin && (
            <button
              onClick={openCreateModal}
              className="flex items-center gap-2 px-4 py-2.5 rounded-xl bg-blue-500 hover:bg-blue-600 transition-colors"
            >
              <Plus className="w-5 h-5" />
              Add User
            </button>
          )}
        </div>
      </div>

      {/* Stats Cards */}
      <div className="grid grid-cols-2 md:grid-cols-5 gap-4">
        {[
          { label: 'Total Users', value: userStats.total, icon: Users, color: 'text-blue-400 bg-blue-500/20' },
          { label: 'Active', value: userStats.active, icon: UserCheck, color: 'text-emerald-400 bg-emerald-500/20' },
          { label: 'Inactive', value: userStats.inactive, icon: UserX, color: 'text-red-400 bg-red-500/20' },
          { label: 'Super Admins', value: userStats.superAdmins, icon: ShieldCheck, color: 'text-purple-400 bg-purple-500/20' },
          { label: 'Dept Admins', value: userStats.deptAdmins, icon: ShieldAlert, color: 'text-amber-400 bg-amber-500/20' },
        ].map((stat) => (
          <div key={stat.label} className="bg-card rounded-xl p-4 border border-border">
            <div className="flex items-center gap-3">
              <div className={clsx('w-10 h-10 rounded-lg flex items-center justify-center', stat.color)}>
                <stat.icon className="w-5 h-5" />
              </div>
              <div>
                <p className="text-2xl font-semibold">{stat.value}</p>
                <p className="text-xs text-muted-foreground">{stat.label}</p>
              </div>
            </div>
          </div>
        ))}
      </div>

      {/* Search and Filters */}
      <div className="flex flex-col md:flex-row gap-4">
        <div className="relative flex-1 max-w-md">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-5 h-5 text-muted-foreground" />
          <input
            type="text"
            placeholder="Search by name or email..."
            value={searchQuery}
            onChange={(e) => {
              onSearchChange(e.target.value);
              setCurrentPage(1);
            }}
            className="w-full pl-10 pr-4 py-2.5 rounded-xl bg-card border border-border text-foreground placeholder-muted-foreground focus:outline-none focus:ring-2 focus:ring-blue-500"
          />
        </div>
        
        <button
          onClick={() => setShowFilters(!showFilters)}
          className={clsx(
            'flex items-center gap-2 px-4 py-2.5 rounded-xl border transition-colors',
            showFilters || hasActiveFilters
              ? 'bg-blue-500/20 border-blue-500/50 text-blue-400'
              : 'bg-card border-border hover:bg-muted'
          )}
        >
          <Filter className="w-5 h-5" />
          Filters
          {hasActiveFilters && (
            <span className="w-5 h-5 rounded-full bg-blue-500 text-white text-xs flex items-center justify-center">
              !
            </span>
          )}
        </button>

        {hasActiveFilters && (
          <button
            onClick={clearFilters}
            className="text-sm text-muted-foreground hover:text-foreground transition-colors"
          >
            Clear all
          </button>
        )}
      </div>

      {/* Filter Panel */}
      {showFilters && (
        <div className="bg-card rounded-xl border border-border p-4 grid grid-cols-1 md:grid-cols-4 gap-4">
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1.5">Department</label>
            <select
              value={filters.department}
              onChange={(e) => {
                setFilters({ ...filters, department: e.target.value });
                setCurrentPage(1);
              }}
              className="w-full px-3 py-2 rounded-lg bg-muted border border-border text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            >
              <option value="">All Departments</option>
              {departments.map(dept => (
                <option key={dept} value={dept}>{dept}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1.5">Access Level</label>
            <select
              value={filters.accessLevel}
              onChange={(e) => {
                setFilters({ ...filters, accessLevel: e.target.value });
                setCurrentPage(1);
              }}
              className="w-full px-3 py-2 rounded-lg bg-muted border border-border text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            >
              <option value="">All Levels</option>
              <option value="L1">L1 - Basic</option>
              <option value="L2">L2 - Standard</option>
              <option value="L3">L3 - Elevated</option>
            </select>
          </div>
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1.5">Status</label>
            <select
              value={filters.status}
              onChange={(e) => {
                setFilters({ ...filters, status: e.target.value as UserFilters['status'] });
                setCurrentPage(1);
              }}
              className="w-full px-3 py-2 rounded-lg bg-muted border border-border text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            >
              <option value="all">All Status</option>
              <option value="active">Active Only</option>
              <option value="inactive">Inactive Only</option>
            </select>
          </div>
          <div>
            <label className="block text-xs font-medium text-muted-foreground mb-1.5">Admin Type</label>
            <select
              value={filters.adminType}
              onChange={(e) => {
                setFilters({ ...filters, adminType: e.target.value as UserFilters['adminType'] });
                setCurrentPage(1);
              }}
              className="w-full px-3 py-2 rounded-lg bg-muted border border-border text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            >
              <option value="all">All Users</option>
              <option value="super">Super Admins</option>
              <option value="dept">Dept Admins</option>
              <option value="regular">Regular Users</option>
            </select>
          </div>
        </div>
      )}

      {/* Bulk Actions Bar */}
      {selectedUsers.size > 0 && (
        <div className="bg-blue-500/10 border border-blue-500/30 rounded-xl p-4 flex items-center justify-between">
          <span className="text-blue-400">
            {selectedUsers.size} user{selectedUsers.size > 1 ? 's' : ''} selected
          </span>
          <div className="flex items-center gap-2">
            <button
              onClick={handleBulkActivate}
              disabled={isSubmitting}
              className="flex items-center gap-2 px-3 py-1.5 rounded-lg bg-emerald-500/20 text-emerald-400 hover:bg-emerald-500/30 transition-colors text-sm"
            >
              <UserCheck className="w-4 h-4" />
              Activate
            </button>
            <button
              onClick={handleBulkDeactivate}
              disabled={isSubmitting}
              className="flex items-center gap-2 px-3 py-1.5 rounded-lg bg-red-500/20 text-red-400 hover:bg-red-500/30 transition-colors text-sm"
            >
              <UserX className="w-4 h-4" />
              Deactivate
            </button>
            <button
              onClick={() => setSelectedUsers(new Set())}
              className="px-3 py-1.5 rounded-lg text-muted-foreground hover:text-foreground transition-colors text-sm"
            >
              Clear
            </button>
          </div>
        </div>
      )}

      {/* Users Table */}
      <div className="bg-card rounded-xl border border-border overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full">
            <thead className="bg-muted/50">
              <tr>
                <th className="w-12 px-4 py-4">
                  <button
                    onClick={handleSelectAll}
                    className="p-1 rounded hover:bg-muted"
                  >
                    {selectedUsers.size === paginatedUsers.length && paginatedUsers.length > 0 ? (
                      <CheckSquare className="w-5 h-5 text-blue-400" />
                    ) : (
                      <Square className="w-5 h-5 text-muted-foreground" />
                    )}
                  </button>
                </th>
                <th 
                  className="text-left px-4 py-4 text-sm font-medium text-muted-foreground cursor-pointer hover:text-foreground"
                  onClick={() => handleSort('name')}
                >
                  User <SortIcon field="name" />
                </th>
                <th 
                  className="text-left px-4 py-4 text-sm font-medium text-muted-foreground cursor-pointer hover:text-foreground"
                  onClick={() => handleSort('department')}
                >
                  Department <SortIcon field="department" />
                </th>
                <th className="text-left px-4 py-4 text-sm font-medium text-muted-foreground">Role</th>
                <th 
                  className="text-left px-4 py-4 text-sm font-medium text-muted-foreground cursor-pointer hover:text-foreground"
                  onClick={() => handleSort('access_level')}
                >
                  Access <SortIcon field="access_level" />
                </th>
                <th className="text-left px-4 py-4 text-sm font-medium text-muted-foreground">Status</th>
                <th 
                  className="text-left px-4 py-4 text-sm font-medium text-muted-foreground cursor-pointer hover:text-foreground"
                  onClick={() => handleSort('last_active')}
                >
                  Last Active <SortIcon field="last_active" />
                </th>
                <th className="text-right px-4 py-4 text-sm font-medium text-muted-foreground">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {paginatedUsers.length === 0 ? (
                <tr>
                  <td colSpan={8} className="px-6 py-12 text-center">
                    <Users className="w-12 h-12 text-muted-foreground mx-auto mb-3" />
                    <p className="text-muted-foreground">No users found</p>
                    {hasActiveFilters && (
                      <button
                        onClick={clearFilters}
                        className="mt-2 text-sm text-blue-400 hover:text-blue-300"
                      >
                        Clear filters
                      </button>
                    )}
                  </td>
                </tr>
              ) : (
                paginatedUsers.map((u) => (
                  <tr 
                    key={u.id} 
                    className={clsx(
                      'hover:bg-muted/30 transition-colors',
                      selectedUsers.has(u.id) && 'bg-blue-500/10'
                    )}
                  >
                    <td className="px-4 py-3">
                      <button
                        onClick={() => handleSelectUser(u.id)}
                        className="p-1 rounded hover:bg-muted"
                      >
                        {selectedUsers.has(u.id) ? (
                          <CheckSquare className="w-5 h-5 text-blue-400" />
                        ) : (
                          <Square className="w-5 h-5 text-muted-foreground" />
                        )}
                      </button>
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-3">
                        <div className={clsx(
                          'w-10 h-10 rounded-full flex items-center justify-center font-medium text-white',
                          u.is_super_admin 
                            ? 'bg-gradient-to-br from-purple-500 to-pink-500'
                            : u.is_dept_admin
                              ? 'bg-gradient-to-br from-amber-500 to-orange-500'
                              : 'bg-gradient-to-br from-blue-500 to-cyan-400'
                        )}>
                          {u.name.charAt(0).toUpperCase()}
                        </div>
                        <div>
                          <div className="flex items-center gap-2">
                            <p className="font-medium">{u.name}</p>
                            {u.is_super_admin && (
                              <span className="px-1.5 py-0.5 rounded text-xs bg-purple-500/20 text-purple-400">Super</span>
                            )}
                            {u.is_dept_admin && !u.is_super_admin && (
                              <span className="px-1.5 py-0.5 rounded text-xs bg-amber-500/20 text-amber-400">Admin</span>
                            )}
                          </div>
                          <p className="text-sm text-muted-foreground">{u.email}</p>
                        </div>
                      </div>
                    </td>
                    <td className="px-4 py-3 text-muted-foreground">{u.department}</td>
                    <td className="px-4 py-3">
                      <div className="text-muted-foreground">{u.role_title}</div>
                      <div className="text-xs text-muted-foreground">Level {u.role_level}</div>
                    </td>
                    <td className="px-4 py-3">
                      <span className={clsx(
                        'inline-flex items-center px-2 py-1 rounded-lg text-sm',
                        u.access_level === 'L4' ? 'bg-purple-500/20 text-purple-400' :
                        u.access_level === 'L3' ? 'bg-emerald-500/20 text-emerald-400' :
                        u.access_level === 'L2' ? 'bg-blue-500/20 text-blue-400' :
                        'bg-muted/20 text-muted-foreground'
                      )}>
                        {u.access_level}
                      </span>
                    </td>
                    <td className="px-4 py-3">
                      <button
                        onClick={() => handleToggleStatus(u)}
                        className={clsx(
                          'inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-sm transition-colors',
                          u.is_active
                            ? 'bg-emerald-500/20 text-emerald-400 hover:bg-emerald-500/30'
                            : 'bg-red-500/20 text-red-400 hover:bg-red-500/30'
                        )}
                        title={u.is_active ? 'Click to deactivate' : 'Click to activate'}
                      >
                        {u.is_active ? (
                          <><UserCheck className="w-3.5 h-3.5" /> Active</>
                        ) : (
                          <><UserX className="w-3.5 h-3.5" /> Inactive</>
                        )}
                      </button>
                    </td>
                    <td className="px-4 py-3 text-sm text-muted-foreground">
                      {formatDate(u.last_active)}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <div className="flex items-center justify-end gap-1">
                        <button
                          onClick={() => setDetailsUser(u)}
                          className="p-2 rounded-lg hover:bg-muted text-muted-foreground hover:text-foreground"
                          title="View Details"
                        >
                          <Eye className="w-4 h-4" />
                        </button>
                        <button
                          onClick={() => openEditModal(u)}
                          className="p-2 rounded-lg hover:bg-muted text-muted-foreground hover:text-foreground"
                          title="Edit"
                        >
                          <Edit2 className="w-4 h-4" />
                        </button>
                        {currentUser?.is_super_admin && u.id !== currentUser.id && (
                          <button
                            onClick={() => setDeleteConfirm(u)}
                            className="p-2 rounded-lg hover:bg-muted text-red-400"
                            title="Delete"
                          >
                            <Trash2 className="w-4 h-4" />
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        {/* Pagination */}
        {totalPages > 1 && (
          <div className="flex items-center justify-between px-4 py-3 border-t border-border">
            <p className="text-sm text-muted-foreground">
              Showing {((currentPage - 1) * pageSize) + 1} to {Math.min(currentPage * pageSize, processedUsers.length)} of {processedUsers.length}
            </p>
            <div className="flex items-center gap-1">
              <button
                onClick={() => setCurrentPage(1)}
                disabled={currentPage === 1}
                className="p-2 rounded-lg hover:bg-muted disabled:opacity-50 disabled:cursor-not-allowed"
              >
                <ChevronsLeft className="w-4 h-4" />
              </button>
              <button
                onClick={() => setCurrentPage(p => Math.max(1, p - 1))}
                disabled={currentPage === 1}
                className="p-2 rounded-lg hover:bg-muted disabled:opacity-50 disabled:cursor-not-allowed"
              >
                <ChevronLeft className="w-4 h-4" />
              </button>
              
              <div className="flex items-center gap-1 px-2">
                {Array.from({ length: Math.min(5, totalPages) }, (_, i) => {
                  let pageNum;
                  if (totalPages <= 5) {
                    pageNum = i + 1;
                  } else if (currentPage <= 3) {
                    pageNum = i + 1;
                  } else if (currentPage >= totalPages - 2) {
                    pageNum = totalPages - 4 + i;
                  } else {
                    pageNum = currentPage - 2 + i;
                  }
                  return (
                    <button
                      key={pageNum}
                      onClick={() => setCurrentPage(pageNum)}
                      className={clsx(
                        'w-8 h-8 rounded-lg text-sm',
                        currentPage === pageNum
                          ? 'bg-blue-500 text-white'
                          : 'hover:bg-muted'
                      )}
                    >
                      {pageNum}
                    </button>
                  );
                })}
              </div>
              
              <button
                onClick={() => setCurrentPage(p => Math.min(totalPages, p + 1))}
                disabled={currentPage === totalPages}
                className="p-2 rounded-lg hover:bg-muted disabled:opacity-50 disabled:cursor-not-allowed"
              >
                <ChevronLeft className="w-4 h-4 rotate-180" />
              </button>
              <button
                onClick={() => setCurrentPage(totalPages)}
                disabled={currentPage === totalPages}
                className="p-2 rounded-lg hover:bg-muted disabled:opacity-50 disabled:cursor-not-allowed"
              >
                <ChevronsRight className="w-4 h-4" />
              </button>
            </div>
          </div>
        )}
      </div>

      {/* User Details Panel */}
      {detailsUser && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
          <div className="bg-card rounded-xl border border-border w-full max-w-md">
            <div className="flex items-center justify-between p-6 border-b border-border">
              <h3 className="text-xl font-semibold">User Details</h3>
              <button
                onClick={() => setDetailsUser(null)}
                className="p-2 rounded-lg hover:bg-muted"
              >
                <X className="w-5 h-5" />
              </button>
            </div>
            <div className="p-6 space-y-4">
              <div className="flex items-center gap-4">
                <div className={clsx(
                  'w-16 h-16 rounded-full flex items-center justify-center text-2xl font-medium text-white',
                  detailsUser.is_super_admin 
                    ? 'bg-gradient-to-br from-purple-500 to-pink-500'
                    : detailsUser.is_dept_admin
                      ? 'bg-gradient-to-br from-amber-500 to-orange-500'
                      : 'bg-gradient-to-br from-blue-500 to-cyan-400'
                )}>
                  {detailsUser.name.charAt(0).toUpperCase()}
                </div>
                <div>
                  <h4 className="text-xl font-semibold">{detailsUser.name}</h4>
                  <p className="text-muted-foreground">{detailsUser.email}</p>
                  <div className="flex items-center gap-2 mt-1">
                    {detailsUser.is_super_admin && (
                      <span className="px-2 py-0.5 rounded text-xs bg-purple-500/20 text-purple-400">Super Admin</span>
                    )}
                    {detailsUser.is_dept_admin && !detailsUser.is_super_admin && (
                      <span className="px-2 py-0.5 rounded text-xs bg-amber-500/20 text-amber-400">Dept Admin</span>
                    )}
                    <span className={clsx(
                      'px-2 py-0.5 rounded text-xs',
                      detailsUser.is_active ? 'bg-emerald-500/20 text-emerald-400' : 'bg-red-500/20 text-red-400'
                    )}>
                      {detailsUser.is_active ? 'Active' : 'Inactive'}
                    </span>
                  </div>
                </div>
              </div>
              
              <div className="grid grid-cols-2 gap-4 pt-4 border-t border-border">
                <div className="flex items-start gap-3">
                  <Building2 className="w-5 h-5 text-muted-foreground mt-0.5" />
                  <div>
                    <p className="text-xs text-muted-foreground">Department</p>
                    <p className="text-muted-foreground">{detailsUser.department}</p>
                  </div>
                </div>
                <div className="flex items-start gap-3">
                  <Shield className="w-5 h-5 text-muted-foreground mt-0.5" />
                  <div>
                    <p className="text-xs text-muted-foreground">Access Level</p>
                    <p className="text-muted-foreground">{detailsUser.access_level}</p>
                  </div>
                </div>
                <div className="flex items-start gap-3">
                  <Users className="w-5 h-5 text-muted-foreground mt-0.5" />
                  <div>
                    <p className="text-xs text-muted-foreground">Role</p>
                    <p className="text-muted-foreground">{detailsUser.role_title} (L{detailsUser.role_level})</p>
                  </div>
                </div>
                <div className="flex items-start gap-3">
                  <Activity className="w-5 h-5 text-muted-foreground mt-0.5" />
                  <div>
                    <p className="text-xs text-muted-foreground">Conversations</p>
                    <p className="text-muted-foreground">{detailsUser.conversation_count}</p>
                  </div>
                </div>
                <div className="flex items-start gap-3">
                  <Calendar className="w-5 h-5 text-muted-foreground mt-0.5" />
                  <div>
                    <p className="text-xs text-muted-foreground">Created</p>
                    <p className="text-muted-foreground">{formatDate(detailsUser.created_at)}</p>
                  </div>
                </div>
                <div className="flex items-start gap-3">
                  <Clock className="w-5 h-5 text-muted-foreground mt-0.5" />
                  <div>
                    <p className="text-xs text-muted-foreground">Last Active</p>
                    <p className="text-muted-foreground">{formatDate(detailsUser.last_active)}</p>
                  </div>
                </div>
              </div>
              
              <div className="flex justify-end gap-3 pt-4 border-t border-border">
                <button
                  onClick={() => {
                    setDetailsUser(null);
                    openEditModal(detailsUser);
                  }}
                  className="flex items-center gap-2 px-4 py-2.5 rounded-xl bg-blue-500 hover:bg-blue-600 transition-colors"
                >
                  <Edit2 className="w-4 h-4" />
                  Edit User
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Create/Edit User Modal */}
      {showModal && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
          <div className="bg-card rounded-xl border border-border w-full max-w-lg max-h-[90vh] overflow-y-auto">
            <div className="flex items-center justify-between p-6 border-b border-border">
              <h3 className="text-xl font-semibold">
                {editingUser ? 'Edit User' : 'Add New User'}
              </h3>
              <button
                onClick={() => setShowModal(false)}
                className="p-2 rounded-lg hover:bg-muted"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <form onSubmit={handleSubmit} className="p-6 space-y-4">
              {error && (
                <div className="p-3 rounded-lg bg-red-500/20 text-red-400 text-sm">
                  {error}
                </div>
              )}

              <div>
                <label className="block text-sm font-medium text-muted-foreground mb-1">
                  Email *
                </label>
                <div className="relative">
                  <Mail className="absolute left-3 top-1/2 -translate-y-1/2 w-5 h-5 text-muted-foreground" />
                  <input
                    type="email"
                    required
                    disabled={!!editingUser}
                    value={formData.email}
                    onChange={(e) => setFormData({ ...formData, email: e.target.value })}
                    className="w-full pl-10 pr-4 py-2.5 rounded-xl bg-muted border border-border text-foreground placeholder-muted-foreground focus:outline-none focus:ring-2 focus:ring-blue-500 disabled:opacity-50"
                    placeholder="user@company.com"
                  />
                </div>
              </div>

              <div>
                <label className="block text-sm font-medium text-muted-foreground mb-1">
                  {editingUser ? 'New Password (leave blank to keep)' : 'Password *'}
                </label>
                <div className="relative">
                  <Key className="absolute left-3 top-1/2 -translate-y-1/2 w-5 h-5 text-muted-foreground" />
                  <input
                    type="password"
                    required={!editingUser}
                    minLength={8}
                    value={formData.password}
                    onChange={(e) => setFormData({ ...formData, password: e.target.value })}
                    className="w-full pl-10 pr-4 py-2.5 rounded-xl bg-muted border border-border text-foreground placeholder-muted-foreground focus:outline-none focus:ring-2 focus:ring-blue-500"
                    placeholder={editingUser ? '••••••••' : 'Minimum 8 characters'}
                  />
                </div>
                {formData.password && (
                  <div className="mt-2">
                    <div className="flex items-center gap-2">
                      <div className="flex-1 h-1.5 bg-muted rounded-full overflow-hidden">
                        <div 
                          className={clsx('h-full rounded-full transition-all', getPasswordStrength(formData.password).color)}
                          style={{ width: `${(getPasswordStrength(formData.password).score / 5) * 100}%` }}
                        />
                      </div>
                      <span className={clsx('text-xs', 
                        getPasswordStrength(formData.password).score <= 2 ? 'text-red-400' :
                        getPasswordStrength(formData.password).score <= 3 ? 'text-yellow-400' : 'text-emerald-400'
                      )}>
                        {getPasswordStrength(formData.password).label}
                      </span>
                    </div>
                    <p className="text-xs text-muted-foreground mt-1">
                      Use 8+ chars with uppercase, lowercase, numbers & symbols
                    </p>
                  </div>
                )}
              </div>

              <div>
                <label className="block text-sm font-medium text-muted-foreground mb-1">
                  Full Name *
                </label>
                <input
                  type="text"
                  required
                  value={formData.name}
                  onChange={(e) => setFormData({ ...formData, name: e.target.value })}
                  className="w-full px-4 py-2.5 rounded-xl bg-muted border border-border text-foreground placeholder-muted-foreground focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="John Doe"
                />
              </div>

              <div className="grid grid-cols-2 gap-4">
                <div>
                  <label className="block text-sm font-medium text-muted-foreground mb-1">
                    Department *
                  </label>
                  <select
                    required
                    value={formData.department}
                    onChange={(e) => setFormData({ ...formData, department: e.target.value })}
                    className="w-full px-4 py-2.5 rounded-xl bg-muted border border-border text-foreground focus:outline-none focus:ring-2 focus:ring-blue-500"
                  >
                    <option value="">Select department</option>
                    {["MGMT", "HR", "IT", "FIN", "OTHERS", "ADMIN"].map(d => (
                      <option key={d} value={d}>{d}</option>
                    ))}
                  </select>
                </div>

                <div>
                  <label className="block text-sm font-medium text-muted-foreground mb-1">
                    Role Title *
                  </label>
                  <input
                    type="text"
                    required
                    value={formData.role_title}
                    onChange={(e) => setFormData({ ...formData, role_title: e.target.value })}
                    className="w-full px-4 py-2.5 rounded-xl bg-muted border border-border text-foreground placeholder-muted-foreground focus:outline-none focus:ring-2 focus:ring-blue-500"
                    placeholder="Developer"
                  />
                </div>
              </div>

              <div className="grid grid-cols-2 gap-4">
                <div>
                  <label className="block text-sm font-medium text-muted-foreground mb-1">
                    Role Level *
                  </label>
                  <select
                    required
                    value={formData.role_level}
                    onChange={(e) => setFormData({ ...formData, role_level: parseInt(e.target.value) })}
                    className="w-full px-4 py-2.5 rounded-xl bg-muted border border-border text-foreground focus:outline-none focus:ring-2 focus:ring-blue-500"
                  >
                    <option value={1}>Level 1 - Entry</option>
                    <option value={2}>Level 2 - Mid</option>
                    <option value={3}>Level 3 - Senior</option>
                    <option value={4}>Level 4 - Lead</option>
                    <option value={5}>Level 5 - Executive</option>
                  </select>
                </div>

                <div>
                  <label className="block text-sm font-medium text-muted-foreground mb-1">
                    Access Level *
                  </label>
                  <select
                    required
                    value={formData.access_level}
                    onChange={(e) => setFormData({ ...formData, access_level: e.target.value })}
                    className="w-full px-4 py-2.5 rounded-xl bg-muted border border-border text-foreground focus:outline-none focus:ring-2 focus:ring-blue-500"
                  >
                    <option value="L1">L1 - Basic</option>
                    <option value="L2">L2 - Standard</option>
                    <option value="L3">L3 - Elevated</option>
                  </select>
                </div>
              </div>

              {editingUser && (
                <div className="space-y-3 border-t border-border pt-4">
                  <label className="flex items-center gap-3 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={formData.is_active}
                      onChange={(e) => setFormData({ ...formData, is_active: e.target.checked })}
                      className="w-4 h-4 rounded bg-muted border-border text-blue-500 focus:ring-blue-500"
                    />
                    <span className="text-sm text-muted-foreground">Active User</span>
                  </label>

                  <label className="flex items-center gap-3 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={formData.is_dept_admin}
                      onChange={(e) => setFormData({ ...formData, is_dept_admin: e.target.checked })}
                      className="w-4 h-4 rounded bg-muted border-border text-blue-500 focus:ring-blue-500"
                    />
                    <span className="text-sm text-muted-foreground">Department Admin</span>
                  </label>

                  {currentUser?.is_super_admin && (
                    <label className="flex items-center gap-3 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={formData.is_super_admin}
                        onChange={(e) => setFormData({ ...formData, is_super_admin: e.target.checked })}
                        className="w-4 h-4 rounded bg-muted border-border text-blue-500 focus:ring-blue-500"
                      />
                      <span className="text-sm text-muted-foreground">Super Admin</span>
                    </label>
                  )}
                </div>
              )}

              <div className="flex justify-end gap-3 pt-4 border-t border-border">
                <button
                  type="button"
                  onClick={() => setShowModal(false)}
                  className="px-4 py-2.5 rounded-xl bg-muted hover:bg-muted transition-colors"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={isSubmitting}
                  className="flex items-center gap-2 px-4 py-2.5 rounded-xl bg-blue-500 hover:bg-blue-600 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
                >
                  {isSubmitting && <Loader2 className="w-4 h-4 animate-spin" />}
                  {editingUser ? 'Save Changes' : 'Create User'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Delete Confirmation Modal */}
      {deleteConfirm && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
          <div className="bg-card rounded-xl border border-border w-full max-w-md p-6">
            <div className="flex items-center gap-4 mb-4">
              <div className="w-12 h-12 rounded-full bg-red-500/20 flex items-center justify-center">
                <AlertTriangle className="w-6 h-6 text-red-400" />
              </div>
              <div>
                <h3 className="text-lg font-semibold">Delete User</h3>
                <p className="text-sm text-muted-foreground">This action cannot be undone</p>
              </div>
            </div>

            <p className="text-muted-foreground mb-6">
              Are you sure you want to delete <strong>{deleteConfirm.name}</strong> ({deleteConfirm.email})?
              All associated data will be permanently removed.
            </p>

            {error && (
              <div className="p-3 rounded-lg bg-red-500/20 text-red-400 text-sm mb-4">
                {error}
              </div>
            )}

            <div className="flex justify-end gap-3">
              <button
                onClick={() => {
                  setDeleteConfirm(null);
                  setError(null);
                }}
                className="px-4 py-2.5 rounded-xl bg-muted hover:bg-muted transition-colors"
              >
                Cancel
              </button>
              <button
                onClick={handleDelete}
                disabled={isSubmitting}
                className="flex items-center gap-2 px-4 py-2.5 rounded-xl bg-red-500 hover:bg-red-600 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
              >
                {isSubmitting && <Loader2 className="w-4 h-4 animate-spin" />}
                Delete User
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function AuditLogView() {
  return (
    <div className="space-y-6">
      <h2 className="text-2xl font-semibold">Audit Log</h2>
      <p className="text-muted-foreground">View system activity and user actions.</p>

      <div className="bg-card rounded-xl p-8 border border-border text-center">
        <Activity className="w-12 h-12 text-muted-foreground mx-auto mb-4" />
        <p className="text-muted-foreground">Audit log implementation coming soon.</p>
      </div>
    </div>
  );
}

function SettingsView() {
  const {
    theme,
    productName,
    logoUrl,
    primaryColor,
    accentColor,
    useGradientButtons,
    isLoading,
    isSynced,
    setTheme,
    setProductName,
    setLogoUrl,
    setPrimaryColor,
    setAccentColor,
    setUseGradientButtons,
    resetToDefaults,
  } = useSettingsStore();

  const [localProductName, setLocalProductName] = useState(productName);
  const [localLogoUrl, setLocalLogoUrl] = useState(logoUrl);
  const [localPrimaryColor, setLocalPrimaryColor] = useState(primaryColor || '#3b82f6');
  const [localAccentColor, setLocalAccentColor] = useState(accentColor || '#10b981');
  const [saveMessage, setSaveMessage] = useState('');
  const [isSaving, setIsSaving] = useState(false);

  // Sync local state when store values change
  useEffect(() => {
    setLocalProductName(productName);
  }, [productName]);
  
  useEffect(() => {
    setLocalLogoUrl(logoUrl);
  }, [logoUrl]);
  
  useEffect(() => {
    if (primaryColor) setLocalPrimaryColor(primaryColor);
  }, [primaryColor]);
  
  useEffect(() => {
    if (accentColor) setLocalAccentColor(accentColor);
  }, [accentColor]);

  const handleSaveProductName = async () => {
    setIsSaving(true);
    await setProductName(localProductName);
    setIsSaving(false);
    setSaveMessage('Product name saved!');
    setTimeout(() => setSaveMessage(''), 2000);
  };

  const handleSaveLogoUrl = async () => {
    setIsSaving(true);
    await setLogoUrl(localLogoUrl);
    setIsSaving(false);
    setSaveMessage('Logo URL saved!');
    setTimeout(() => setSaveMessage(''), 2000);
  };

  const handleSavePrimaryColor = async () => {
    // Validate hex color
    if (!/^#[0-9A-Fa-f]{6}$/.test(localPrimaryColor)) {
      setSaveMessage('Invalid color format. Use #RRGGBB');
      setTimeout(() => setSaveMessage(''), 2000);
      return;
    }
    setIsSaving(true);
    await setPrimaryColor(localPrimaryColor);
    setIsSaving(false);
    setSaveMessage('Primary color saved!');
    setTimeout(() => setSaveMessage(''), 2000);
  };

  const handleSaveAccentColor = async () => {
    // Validate hex color
    if (!/^#[0-9A-Fa-f]{6}$/.test(localAccentColor)) {
      setSaveMessage('Invalid color format. Use #RRGGBB');
      setTimeout(() => setSaveMessage(''), 2000);
      return;
    }
    setIsSaving(true);
    await setAccentColor(localAccentColor);
    setIsSaving(false);
    setSaveMessage('Accent color saved!');
    setTimeout(() => setSaveMessage(''), 2000);
  };

  const handleApplyPreset = async (primary: string, accent: string) => {
    setLocalPrimaryColor(primary);
    setLocalAccentColor(accent);
    // Apply immediately
    setIsSaving(true);
    await setPrimaryColor(primary);
    await setAccentColor(accent);
    setIsSaving(false);
    setSaveMessage('Color preset applied!');
    setTimeout(() => setSaveMessage(''), 2000);
  };

  const themeOptions: { value: Theme; label: string; icon: React.ReactNode }[] = [
    { value: 'dark', label: 'Dark', icon: <Moon className="w-5 h-5" /> },
    { value: 'light', label: 'Light', icon: <Sun className="w-5 h-5" /> },
    { value: 'system', label: 'System', icon: <Monitor className="w-5 h-5" /> },
  ];

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-2xl font-semibold">Settings</h2>
          <p className="text-muted-foreground">Configure app appearance and branding.</p>
        </div>
        <div className="flex items-center gap-4">
          {isLoading ? (
            <span className="text-sm text-muted-foreground flex items-center gap-2">
              <div className="w-3 h-3 border-2 border-slate-400 border-t-transparent rounded-full animate-spin" />
              Loading...
            </span>
          ) : isSynced ? (
            <span className="text-sm text-emerald-400 flex items-center gap-1">
              <Check className="w-4 h-4" />
              Synced
            </span>
          ) : (
            <span className="text-sm text-amber-400 flex items-center gap-1">
              <Cloud className="w-4 h-4" />
              Saving...
            </span>
          )}
          <button
            onClick={resetToDefaults}
            className="flex items-center gap-2 px-4 py-2 rounded-lg bg-muted hover:bg-muted text-sm transition-colors"
          >
            <RotateCcw className="w-4 h-4" />
            Reset to Defaults
          </button>
        </div>
      </div>

      {saveMessage && (
        <div className="bg-emerald-500/20 border border-emerald-500/30 text-emerald-400 px-4 py-3 rounded-xl text-sm">
          {saveMessage}
        </div>
      )}

      {/* Theme Settings */}
      <div className="bg-card rounded-xl border border-border p-6">
        <div className="flex items-center gap-3 mb-4">
          <div className="w-10 h-10 rounded-lg bg-purple-500/20 flex items-center justify-center">
            <Palette className="w-5 h-5 text-purple-400" />
          </div>
          <div>
            <h3 className="font-semibold">Theme</h3>
            <p className="text-sm text-muted-foreground">Choose your preferred color scheme</p>
          </div>
        </div>

        <div className="grid grid-cols-3 gap-3">
          {themeOptions.map((option) => (
            <button
              key={option.value}
              onClick={() => setTheme(option.value)}
              className={clsx(
                'flex items-center justify-center gap-2 p-4 rounded-xl border-2 transition-all',
                theme === option.value
                  ? 'border-blue-500 bg-blue-500/10 text-blue-400'
                  : 'border-border hover:border-slate-500 text-muted-foreground'
              )}
            >
              {option.icon}
              <span className="font-medium">{option.label}</span>
            </button>
          ))}
        </div>
      </div>

      {/* Branding Settings */}
      <div className="bg-card rounded-xl border border-border p-6">
        <div className="flex items-center gap-3 mb-6">
          <div className="w-10 h-10 rounded-lg bg-blue-500/20 flex items-center justify-center">
            <Type className="w-5 h-5 text-blue-400" />
          </div>
          <div>
            <h3 className="font-semibold">Branding</h3>
            <p className="text-sm text-muted-foreground">Customize product name and logo</p>
          </div>
        </div>

        <div className="space-y-6">
          {/* Product Name */}
          <div>
            <label className="block text-sm font-medium text-muted-foreground mb-2">Product Name</label>
            <div className="flex gap-3">
              <input
                type="text"
                value={localProductName}
                onChange={(e) => setLocalProductName(e.target.value)}
                placeholder="e.g., EAIP, SAI, Enterprise AI"
                className="flex-1 px-4 py-2.5 rounded-xl bg-muted border border-border text-foreground placeholder-muted-foreground focus:outline-none focus:ring-2 focus:ring-blue-500"
              />
              <button
                onClick={handleSaveProductName}
                disabled={isSaving}
                className="px-4 py-2.5 rounded-xl bg-blue-500 hover:bg-blue-600 font-medium transition-colors disabled:opacity-50"
              >
                {isSaving ? 'Saving...' : 'Save'}
              </button>
            </div>
            <p className="text-xs text-muted-foreground mt-2">This name will appear in the header and page titles.</p>
          </div>

          {/* Logo URL */}
          <div>
            <label className="block text-sm font-medium text-muted-foreground mb-2">Logo URL</label>
            <div className="flex gap-3">
              <input
                type="text"
                value={localLogoUrl}
                onChange={(e) => setLocalLogoUrl(e.target.value)}
                placeholder="https://example.com/logo.png"
                className="flex-1 px-4 py-2.5 rounded-xl bg-muted border border-border text-foreground placeholder-muted-foreground focus:outline-none focus:ring-2 focus:ring-blue-500"
              />
              <button
                onClick={handleSaveLogoUrl}
                disabled={isSaving}
                className="px-4 py-2.5 rounded-xl bg-blue-500 hover:bg-blue-600 font-medium transition-colors disabled:opacity-50"
              >
                {isSaving ? 'Saving...' : 'Save'}
              </button>
            </div>
            <p className="text-xs text-muted-foreground mt-2">Enter a URL to your company logo (recommended: 40x40px PNG).</p>
          </div>

          {/* Logo Preview */}
          {localLogoUrl && (
            <div>
              <label className="block text-sm font-medium text-muted-foreground mb-2">Logo Preview</label>
              <div className="inline-flex items-center gap-3 p-4 bg-muted rounded-xl">
                <img
                  src={localLogoUrl}
                  alt="Logo preview"
                  className="w-10 h-10 object-contain"
                  onError={(e) => {
                    (e.target as HTMLImageElement).style.display = 'none';
                  }}
                />
                <span className="text-lg font-semibold">{localProductName || 'EAIP'}</span>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Colors */}
      <div className="bg-card rounded-xl border border-border p-6">
        <div className="flex items-center gap-3 mb-4">
          <div className="w-10 h-10 rounded-lg bg-amber-500/20 flex items-center justify-center">
            <Palette className="w-5 h-5 text-amber-400" />
          </div>
          <div>
            <h3 className="font-semibold">Colors</h3>
            <p className="text-sm text-muted-foreground">Customize the app's color scheme</p>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          <div>
            <label className="block text-sm font-medium text-muted-foreground mb-2">Primary Color</label>
            <p className="text-xs text-muted-foreground mb-3">Used for buttons, links, and active states</p>
            <div className="flex items-center gap-3">
              <input
                type="color"
                value={/^#[0-9A-Fa-f]{6}$/.test(localPrimaryColor) ? localPrimaryColor : '#3b82f6'}
                onChange={(e) => setLocalPrimaryColor(e.target.value)}
                className="w-12 h-12 rounded-lg border border-border cursor-pointer"
              />
              <input
                type="text"
                value={localPrimaryColor}
                onChange={(e) => {
                  const val = e.target.value;
                  // Allow typing but only accept valid hex
                  if (val === '' || val === '#' || /^#[0-9A-Fa-f]{0,6}$/.test(val)) {
                    setLocalPrimaryColor(val);
                  }
                }}
                placeholder="#3b82f6"
                maxLength={7}
                className="flex-1 px-3 py-2 rounded-lg bg-muted border border-border text-foreground focus:outline-none focus:ring-2 focus:ring-blue-500 font-mono"
              />
              <button
                onClick={handleSavePrimaryColor}
                disabled={isSaving}
                className="px-4 py-2 rounded-lg bg-blue-500 hover:bg-blue-600 text-white font-medium transition-colors disabled:opacity-50"
              >
                {isSaving ? 'Saving...' : 'Save'}
              </button>
            </div>
          </div>
          <div>
            <label className="block text-sm font-medium text-muted-foreground mb-2">Accent Color</label>
            <p className="text-xs text-muted-foreground mb-3">Used for success states and secondary highlights</p>
            <div className="flex items-center gap-3">
              <input
                type="color"
                value={/^#[0-9A-Fa-f]{6}$/.test(localAccentColor) ? localAccentColor : '#10b981'}
                onChange={(e) => setLocalAccentColor(e.target.value)}
                className="w-12 h-12 rounded-lg border border-border cursor-pointer"
              />
              <input
                type="text"
                value={localAccentColor}
                onChange={(e) => {
                  const val = e.target.value;
                  // Allow typing but only accept valid hex
                  if (val === '' || val === '#' || /^#[0-9A-Fa-f]{0,6}$/.test(val)) {
                    setLocalAccentColor(val);
                  }
                }}
                placeholder="#10b981"
                maxLength={7}
                className="flex-1 px-3 py-2 rounded-lg bg-muted border border-border text-foreground focus:outline-none focus:ring-2 focus:ring-blue-500 font-mono"
              />
              <button
                onClick={handleSaveAccentColor}
                disabled={isSaving}
                className="px-4 py-2 rounded-lg bg-blue-500 hover:bg-blue-600 text-white font-medium transition-colors disabled:opacity-50"
              >
                {isSaving ? 'Saving...' : 'Save'}
              </button>
            </div>
          </div>
        </div>

        {/* Color Presets */}
        <div className="mt-6 pt-6 border-t border-border">
          <p className="text-sm font-medium text-muted-foreground mb-3">Quick Presets</p>
          <div className="flex flex-wrap gap-2">
            {[
              { name: 'Blue', primary: '#3b82f6', accent: '#10b981' },
              { name: 'Purple', primary: '#8b5cf6', accent: '#f59e0b' },
              { name: 'Pink', primary: '#ec4899', accent: '#14b8a6' },
              { name: 'Orange', primary: '#f97316', accent: '#06b6d4' },
              { name: 'Green', primary: '#22c55e', accent: '#6366f1' },
            ].map((preset) => (
              <button
                key={preset.name}
                onClick={() => handleApplyPreset(preset.primary, preset.accent)}
                disabled={isSaving}
                className="flex items-center gap-2 px-3 py-1.5 rounded-lg border border-border hover:bg-muted transition-colors text-sm disabled:opacity-50"
              >
                <div
                  className="w-4 h-4 rounded-full"
                  style={{ backgroundColor: preset.primary }}
                />
                <span>{preset.name}</span>
              </button>
            ))}
          </div>
        </div>

        {/* Gradient Toggle */}
        <div className="mt-6 pt-6 border-t border-border">
          <div className="flex items-center justify-between">
            <div>
              <p className="text-sm font-medium">Gradient Buttons</p>
              <p className="text-xs text-muted-foreground">Use gradient colors for primary action buttons</p>
            </div>
            <button
              onClick={() => setUseGradientButtons(!useGradientButtons)}
              className={`relative w-12 h-6 rounded-full transition-colors ${
                useGradientButtons ? 'bg-blue-500' : 'bg-muted'
              }`}
            >
              <div
                className={`absolute top-1 w-4 h-4 rounded-full bg-white transition-transform ${
                  useGradientButtons ? 'translate-x-7' : 'translate-x-1'
                }`}
              />
            </button>
          </div>
          {/* Preview */}
          <div className="mt-4 flex items-center gap-4">
            <span className="text-xs text-muted-foreground">Preview:</span>
            <button
              className={`px-4 py-2 rounded-xl text-white font-medium ${
                useGradientButtons
                  ? 'bg-gradient-to-r from-blue-500 to-cyan-400'
                  : 'bg-blue-500'
              }`}
            >
              Sample Button
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
