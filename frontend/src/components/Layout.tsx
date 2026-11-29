import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { useUser, useAuth } from "../auth/AuthContext";

export default function Layout() {
  const user = useUser();
  const { logout } = useAuth();
  const navigate = useNavigate();
  const isAdmin = user.role === "admin";

  function signOut() {
    // Explicit sign-out goes to a clean login screen; the next user must not land on this user's
    // last page and filters. (logout() also clears cached data.)
    navigate("/login", { replace: true });
    logout();
  }

  return (
    <div className="app">
      <header className="topbar">
        <span className="brand">
          <img src="/favicon.svg" alt="" className="brand-logo" />
          MRA Coding Platform
        </span>
        <nav>
          <NavLink to="/queue">Work Queue</NavLink>
          {isAdmin && <NavLink to="/uploads">Uploads</NavLink>}
          {isAdmin && <NavLink to="/admin/users">Users &amp; Access</NavLink>}
          {isAdmin && <NavLink to="/admin/access-log">Access Log</NavLink>}
        </nav>
        <span className="spacer" />
        <span className="who">
          {user.full_name} <span className={`role-badge role-${user.role}`}>{user.role}</span>
        </span>
        <button className="btn btn-ghost" onClick={signOut}>
          Sign out
        </button>
      </header>
      <main className="content">
        <Outlet />
      </main>
    </div>
  );
}
