import { useState } from "react";
import { refreshScheme } from "../api/schemes";
import { useAuth } from "../auth/AuthContext";

const ONE_DAY = 24 * 60 * 60 * 1000;

function SchemeWarning({ scheme, onFresh }) {
  const { session } = useAuth();
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState("");

  if (scheme.status === "verified") {
    return null;
  }

  let updatedDate = null;
  let recentlyUpdated = false;

  if (scheme.updated_at) {
    updatedDate = new Date(scheme.updated_at);
    recentlyUpdated = Date.now() - updatedDate.getTime() < ONE_DAY;
  }

  const showButton = session && !recentlyUpdated;

  function handleClick() {
    setLoading(true);
    setMessage("");

    refreshScheme(scheme.scheme_name, session.access_token)
      .then((freshScheme) => {
        onFresh(freshScheme);
        setLoading(false);
      })
      .catch((error) => {
        setMessage(error.message);
        setLoading(false);
      });
  }

  return (
    <div className="scheme-warning">
      <p>
        <strong>Not yet verified.</strong> Some details may be wrong or outdated. Check the official website before applying.
      </p>

      {scheme.official_link && (
        <a href={scheme.official_link} target="_blank" rel="noopener noreferrer">
          Open official website
        </a>
      )}

      {updatedDate && <p>Last updated: {updatedDate.toLocaleDateString("en-IN")}</p>}

      {showButton && (
        <button type="button" className="primary-button" onClick={handleClick} disabled={loading}>
          {loading ? "Getting a fresh copy..." : "Get a fresh copy"}
        </button>
      )}

      {message && <p>{message}</p>}
    </div>
  );
}

export default SchemeWarning;